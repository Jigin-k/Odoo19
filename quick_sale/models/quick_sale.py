from odoo import Command, api, models
from odoo.exceptions import UserError
from odoo.fields import Domain


class QuickSale(models.AbstractModel):
    _name = "quick.sale"
    _description = "Quick Sale"

    def _warehouse(self):
        warehouse = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        if not warehouse:
            raise UserError("Please create a warehouse first.")
        return warehouse

    def _default_customer(self):
        return self.env.company.qs_customer_id or self.env.ref("quick_sale.walk_in_customer")

    @api.model
    def load_config(self):
        company = self.env.company
        journals = self.env["account.journal"].search(
            [("type", "in", ("cash", "bank")), ("company_id", "=", company.id)]
        )
        customer = self._default_customer()
        return {
            "customer": {"id": customer.id, "name": customer.display_name},
            "journals": journals.read(["name"]),
            "journal_id": (company.qs_journal_id or journals[:1]).id,
            "auto_payment": company.qs_auto_payment,
            "allow_price_edit": company.qs_allow_price_edit,
            "currency_id": company.currency_id.id,
        }

    @api.model
    def search_products(self, term):
        base = Domain("sale_ok", "=", True)
        Product = self.env["product.product"].with_context(warehouse_id=self._warehouse().id)
        products = Product.search(base & Domain("barcode", "=", term), limit=1) if term else Product
        if not products:
            match = Domain("name", "ilike", term) | Domain("default_code", "ilike", term)
            products = Product.search(base & match, limit=20)
        return [{
            "id": p.id,
            "name": p.display_name,
            "barcode": p.barcode,
            "price": p.lst_price,
            "storable": p.is_storable,
            "stock": p.free_qty,
        } for p in products]

    @api.model
    def search_customers(self, term):
        partners = self.env["res.partner"].search([("name", "ilike", term)], limit=8)
        return [{"id": p.id, "name": p.display_name} for p in partners]

    def _prepare_lines(self, lines):
        if not lines:
            raise UserError("Add at least one product.")
        result = []
        for line in lines:
            product = self.env["product.product"].browse(line["product_id"])
            qty = float(line["qty"] or 0)
            discount = float(line["discount"] or 0)
            price = float(line["price"] or 0) if self.env.company.qs_allow_price_edit else product.lst_price
            if qty <= 0 or price < 0 or not 0 <= discount <= 100:
                raise UserError("Check quantity, price and discount of %s." % product.display_name)
            result.append((product, qty, price, discount))
        return result

    @api.model
    def get_total(self, lines, partner_id):
        company = self.env.company
        partner = self.env["res.partner"].browse(partner_id)
        position = self.env["account.fiscal.position"]._get_fiscal_position(partner)
        total = 0.0
        for product, qty, price, discount in self._prepare_lines(lines):
            taxes = position.map_tax(product.taxes_id.filtered_domain(
                self.env["account.tax"]._check_company_domain(company)
            ))
            total += taxes.compute_all(
                price * (1 - discount / 100), company.currency_id, qty, product, partner
            )["total_included"]
        return total

    def _check_stock(self, items, warehouse):
        needed = {}
        for product, qty, _price, _discount in items:
            if product.is_storable:
                needed[product] = needed.get(product, 0) + qty
        for product, qty in needed.items():
            available = product.with_context(warehouse_id=warehouse.id).free_qty
            if product.uom_id.compare(qty, available) > 0:
                raise UserError("Only %s of %s available." % (available, product.display_name))

    def _create_invoice(self, items, partner):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "currency_id": self.env.company.currency_id.id,
            "invoice_line_ids": [Command.create({
                "product_id": product.id,
                "quantity": qty,
                "price_unit": price,
                "discount": discount,
            }) for product, qty, price, discount in items],
        })
        invoice.action_post()
        return invoice

    def _deliver(self, items, partner, warehouse, origin):
        goods = [item for item in items if item[0].type == "consu"]
        if not goods:
            return self.env["stock.picking"]
        source = warehouse.lot_stock_id
        destination = self.env.ref("stock.stock_location_customers")
        picking = self.env["stock.picking"].create({
            "partner_id": partner.id,
            "picking_type_id": warehouse.out_type_id.id,
            "location_id": source.id,
            "location_dest_id": destination.id,
            "origin": origin,
            "move_ids": [Command.create({
                "product_id": product.id,
                "product_uom_qty": qty,
                "product_uom": product.uom_id.id,
                "location_id": source.id,
                "location_dest_id": destination.id,
            }) for product, qty, _price, _discount in goods],
        })
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            if not move.product_id.is_storable:
                move.quantity = move.product_uom_qty
        picking.move_ids.picked = True
        picking.with_context(skip_backorder=True, skip_sms=True).button_validate()
        if picking.state != "done":
            raise UserError("Delivery could not be validated. Check lots or serial numbers.")
        return picking

    def _pay(self, invoice, journal_id):
        if not journal_id:
            raise UserError("Select a Cash or Bank journal.")
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({"journal_id": journal_id}).action_create_payments()

    @api.model
    def confirm_sale(self, lines, partner_id=False, journal_id=False):
        company = self.env.company
        partner = self.env["res.partner"].browse(partner_id) if partner_id else self._default_customer()
        warehouse = self._warehouse()
        items = self._prepare_lines(lines)
        self._check_stock(items, warehouse)
        invoice = self._create_invoice(items, partner)
        self._deliver(items, partner, warehouse, invoice.name)
        if company.qs_auto_payment and invoice.amount_total:
            self._pay(invoice, journal_id or company.qs_journal_id.id)
        return {"id": invoice.id, "name": invoice.name}
