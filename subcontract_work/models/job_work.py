from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class JobWork(models.Model):
    _name = "job.work"
    _inherit = ["mail.thread"]
    _order = "id desc"

    name = fields.Char(default="New", readonly=True, copy=False)
    vendor_id = fields.Many2one("res.partner", required=True, domain=[("type", "=", "contact")])
    date = fields.Date(default=fields.Date.context_today)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    warehouse_id = fields.Many2one(
        "stock.warehouse", required=True,
        default=lambda self: self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1),
    )
    state = fields.Selection(
        [("draft", "Draft"), ("sent", "Sent"), ("received", "Received"), ("invoiced", "Invoiced")],
        default="draft", tracking=True, copy=False,
    )

    material_ids = fields.One2many("job.work.material", "work_id", copy=True)
    finished_ids = fields.One2many("job.work.finished", "work_id", copy=True)
    send_lot_ids = fields.One2many("job.work.lot", "work_id", domain=[("kind", "=", "send")], context={"default_kind": "send"})
    receive_lot_ids = fields.One2many("job.work.lot", "work_id", domain=[("kind", "=", "receive")], context={"default_kind": "receive"})
    material_product_ids = fields.Many2many("product.product", compute="_compute_product_ids")
    finished_product_ids = fields.Many2many("product.product", compute="_compute_product_ids")

    service_product_id = fields.Many2one("product.product", domain=[("type", "=", "service")])
    service_charge = fields.Monetary()
    include_in_cost = fields.Boolean(string="Add Service Cost to Product Cost")

    picking_ids = fields.One2many("stock.picking", "job_work_id")
    bill_ids = fields.One2many("account.move", "job_work_id")
    picking_count = fields.Integer(compute="_compute_counts")
    bill_count = fields.Integer(compute="_compute_counts")

    material_cost = fields.Monetary(compute="_compute_cost")
    service_cost = fields.Monetary(compute="_compute_cost")
    total_cost = fields.Monetary(compute="_compute_cost")
    unit_cost = fields.Monetary(compute="_compute_cost")

    def _next_sequence(self):
        seq = self.env["ir.sequence"].next_by_code("job.work")
        if not seq:
            self.env["ir.sequence"].sudo().create({
                "name": "Job Work",
                "code": "job.work",
                "prefix": "JW/",
                "padding": 4,
                "company_id": False,
            })
            seq = self.env["ir.sequence"].next_by_code("job.work")
        return seq or "New"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["name"] = self._next_sequence()
        return super().create(vals_list)

    @api.depends("material_ids.product_id", "finished_ids.product_id")
    def _compute_product_ids(self):
        for rec in self:
            rec.material_product_ids = rec.material_ids.product_id.filtered(lambda p: p.tracking != "none")
            rec.finished_product_ids = rec.finished_ids.product_id

    @api.depends("picking_ids", "bill_ids")
    def _compute_counts(self):
        for rec in self:
            rec.picking_count = len(rec.picking_ids)
            rec.bill_count = len(rec.bill_ids)

    @api.depends("material_ids.cost", "finished_ids.qty", "bill_ids.amount_untaxed", "bill_ids.state")
    def _compute_cost(self):
        for rec in self:
            rec.material_cost = sum(rec.material_ids.mapped("cost"))
            rec.service_cost = sum(rec.bill_ids.filtered(lambda b: b.state != "cancel").mapped("amount_untaxed"))
            rec.total_cost = rec.material_cost + rec.service_cost
            qty = sum(rec.finished_ids.mapped("qty"))
            rec.unit_cost = rec.total_cost / qty if qty else 0

    def _vendor_location(self):
        Location = self.env["stock.location"].sudo()
        parent = (
            self.env.ref("job_work.location_job_work", raise_if_not_found=False)
            or Location.search(
                [("name", "=", "Subcontract Work"), ("usage", "=", "view"), ("location_id", "=", False)],
                limit=1,
            )
            or Location.create({"name": "Subcontract Work", "usage": "view", "company_id": False})
        )
        location = Location.search([("location_id", "=", parent.id), ("name", "=", self.vendor_id.name)], limit=1)
        return location or Location.create({
            "name": self.vendor_id.name,
            "usage": "internal",
            "location_id": parent.id,
            "company_id": self.company_id.id,
        })

    def _transfer(self, picking_type, source, destination, lines):
        moves = []
        for product, qty, lot, lot_name in lines:
            moves.append(Command.create({
                "product_id": product.id,
                "product_uom_qty": qty,
                "product_uom": product.uom_id.id,
                "location_id": source.id,
                "location_dest_id": destination.id,
                "move_line_ids": [Command.create({
                    "product_id": product.id,
                    "quantity": qty,
                    "lot_id": lot.id or False,
                    "lot_name": lot_name or False,
                    "location_id": source.id,
                    "location_dest_id": destination.id,
                    "picked": True,
                })],
            }))
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "partner_id": self.vendor_id.id,
            "location_id": source.id,
            "location_dest_id": destination.id,
            "origin": self.name,
            "job_work_id": self.id,
            "move_ids": moves,
        })
        picking.action_confirm()
        picking.move_ids.picked = True
        picking.with_context(skip_backorder=True, skip_sms=True).button_validate()
        if picking.state != "done":
            raise UserError("Transfer %s could not be validated." % picking.name)

    def _send_lines(self):
        lines = []
        for material in self.material_ids:
            product = material.product_id
            lots = self.send_lot_ids.filtered(lambda l: l.product_id == product)
            rounding = product.uom_id.rounding
            if product.tracking == "none":
                free = product.with_context(warehouse_id=self.warehouse_id.id).free_qty
                if float_compare(free, material.qty, precision_rounding=rounding) < 0:
                    raise UserError("Only %s of %s in stock." % (free, product.display_name))
                lines.append((product, material.qty, self.env["stock.lot"], False))
                continue
            if float_compare(sum(lots.mapped("qty")), material.qty, precision_rounding=rounding) != 0:
                raise UserError("Lots of %s must add up to %s." % (product.display_name, material.qty))
            for lot in lots:
                if float_compare(lot.qty, lot.available, precision_rounding=rounding) > 0:
                    raise UserError("Lot %s has only %s available." % (lot.lot_id.name, lot.available))
                if product.tracking == "serial" and lot.qty != 1:
                    raise UserError("Serial %s must have quantity 1." % lot.lot_id.name)
                lines.append((product, lot.qty, lot.lot_id, False))
        return lines

    def action_send(self):
        self.ensure_one()
        if not self.material_ids:
            raise UserError("Add raw materials first.")
        if not self.finished_ids:
            raise UserError("Add the finished goods expected from the vendor.")
        lines = self._send_lines()
        self._transfer(self.warehouse_id.int_type_id, self.warehouse_id.lot_stock_id, self._vendor_location(), lines)
        self.state = "sent"

    def action_receive(self):
        self.ensure_one()
        pending = self.receive_lot_ids.filtered(lambda l: not l.done)
        if not pending:
            raise UserError("Enter the received products and lots first.")
        for finished in self.finished_ids:
            lots = self.receive_lot_ids.filtered(lambda l: l.product_id == finished.product_id)
            if float_compare(sum(lots.mapped("qty")), finished.qty, precision_rounding=finished.product_id.uom_id.rounding) > 0:
                raise UserError("Received more than ordered for %s." % finished.product_id.display_name)
        for lot in pending:
            if lot.product_id.tracking != "none" and not lot.lot_name:
                raise UserError("Enter a lot/serial number for %s." % lot.product_id.display_name)
            if lot.product_id.tracking == "serial" and lot.qty != 1:
                raise UserError("Serial %s must have quantity 1." % lot.lot_name)
        lines = [(l.product_id, l.qty, self.env["stock.lot"], l.lot_name) for l in pending]
        self._transfer(self.warehouse_id.in_type_id, self._vendor_location(), self.warehouse_id.lot_stock_id, lines)
        pending.done = True
        if all(f.received_qty >= f.qty for f in self.finished_ids):
            self.state = "received"

    def action_create_bill(self):
        self.ensure_one()
        if not self.service_product_id or not self.service_charge:
            raise UserError("Select the service product and enter the service charge.")
        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor_id.id,
            "invoice_date": fields.Date.context_today(self),
            "invoice_origin": self.name,
            "job_work_id": self.id,
            "invoice_line_ids": [Command.create({
                "product_id": self.service_product_id.id,
                "name": "%s - %s" % (self.service_product_id.display_name, self.name),
                "quantity": 1,
                "price_unit": self.service_charge,
            })],
        })
        bill.action_post()
        if self.include_in_cost:
            receipts = self.picking_ids.filtered(lambda p: p.picking_type_code == "incoming")
            self.env["stock.landed.cost"].create({
                "picking_ids": [Command.set(receipts.ids)],
                "vendor_bill_id": bill.id,
                "cost_lines": [Command.create({
                    "name": self.service_product_id.name,
                    "product_id": self.service_product_id.id,
                    "price_unit": self.service_charge,
                    "split_method": "by_quantity",
                })],
            }).button_validate()
        self.state = "invoiced"

    def action_view_pickings(self):
        return {
            "type": "ir.actions.act_window",
            "name": "Transfers",
            "res_model": "stock.picking",
            "view_mode": "list,form",
            "domain": [("job_work_id", "=", self.id)],
        }

    def action_view_bills(self):
        return {
            "type": "ir.actions.act_window",
            "name": "Vendor Bills",
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("job_work_id", "=", self.id)],
            "context": {"default_move_type": "in_invoice"},
        }


class JobWorkMaterial(models.Model):
    _name = "job.work.material"

    work_id = fields.Many2one("job.work", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", required=True, domain=[("type", "=", "consu")])
    uom_id = fields.Many2one(related="product_id.uom_id")
    qty = fields.Float(default=1)
    cost = fields.Float(compute="_compute_cost")

    @api.depends("qty", "product_id.standard_price")
    def _compute_cost(self):
        for rec in self:
            rec.cost = rec.qty * rec.product_id.standard_price


class JobWorkFinished(models.Model):
    _name = "job.work.finished"

    work_id = fields.Many2one("job.work", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", required=True, domain=[("type", "=", "consu")])
    uom_id = fields.Many2one(related="product_id.uom_id")
    qty = fields.Float(default=1)
    received_qty = fields.Float(compute="_compute_received")

    @api.depends("work_id.receive_lot_ids.qty", "work_id.receive_lot_ids.done")
    def _compute_received(self):
        for rec in self:
            lots = rec.work_id.receive_lot_ids.filtered(lambda l: l.done and l.product_id == rec.product_id)
            rec.received_qty = sum(lots.mapped("qty"))


class JobWorkLot(models.Model):
    _name = "job.work.lot"

    work_id = fields.Many2one("job.work", required=True, ondelete="cascade")
    kind = fields.Selection([("send", "Send"), ("receive", "Receive")], required=True)
    product_id = fields.Many2one("product.product", required=True)
    lot_id = fields.Many2one("stock.lot")
    lot_name = fields.Char(string="Lot/Serial")
    qty = fields.Float(default=1)
    available = fields.Float(compute="_compute_available")
    done = fields.Boolean(copy=False)

    @api.depends("lot_id", "work_id.warehouse_id")
    def _compute_available(self):
        for rec in self:
            quants = self.env["stock.quant"].search([
                ("lot_id", "=", rec.lot_id.id),
                ("location_id", "child_of", rec.work_id.warehouse_id.lot_stock_id.id),
            ]) if rec.lot_id else self.env["stock.quant"]
            rec.available = sum(quants.mapped("quantity")) - sum(quants.mapped("reserved_quantity"))

    @api.constrains("qty")
    def _check_qty(self):
        if any(rec.qty <= 0 for rec in self):
            raise UserError("Quantity must be greater than zero.")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    job_work_id = fields.Many2one("job.work", copy=False)


class AccountMove(models.Model):
    _inherit = "account.move"

    job_work_id = fields.Many2one("job.work", copy=False)
