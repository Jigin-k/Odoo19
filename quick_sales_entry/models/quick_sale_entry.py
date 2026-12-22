from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class QuickSaleEntry(models.Model):
    _name = 'quick.sale.entry'
    _description = 'Quick Sale Entry'
    _order = 'id desc'

    partner_id = fields.Many2one('res.partner', string='Customer')
    barcode = fields.Char(string='Barcode')
    line_ids = fields.One2many('quick.sale.entry.line', 'entry_id', string='Products')
    allow_price_edit = fields.Boolean()
    amount_total = fields.Float(string='Total', compute='_compute_amount_total', store=True)
    state = fields.Selection([('draft', 'Draft'), ('done', 'Done')], default='draft', readonly=True)
    invoice_id = fields.Many2one('account.move', string='Invoice', readonly=True)
    picking_id = fields.Many2one('stock.picking', string='Delivery', readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        config = self.env['quick.sale.config'].get_config(self.env)
        if 'partner_id' in fields_list:
            values['partner_id'] = config.default_partner_id.id
        if 'allow_price_edit' in fields_list:
            values['allow_price_edit'] = config.allow_price_edit
        return values

    @api.depends('partner_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.partner_id.name or 'Quick Sale'

    @api.depends('line_ids.subtotal')
    def _compute_amount_total(self):
        for rec in self:
            rec.amount_total = sum(rec.line_ids.mapped('subtotal'))

    @api.onchange('barcode')
    def _onchange_barcode(self):
        if not self.barcode:
            return
        product = self.env['product.product'].search([
            ('barcode', '=', self.barcode),
            ('sale_ok', '=', True),
        ], limit=1)
        code = self.barcode
        self.barcode = False
        if not product:
            return {
                'warning': {
                    'title': _('Product Not Found'),
                    'message': _('No product found with barcode %s.') % code,
                }
            }
        existing = self.line_ids.filtered(lambda l: l.product_id == product)
        if existing:
            existing[0].quantity += 1.0
        else:
            self.line_ids = [(0, 0, {
                'product_id': product.id,
                'quantity': 1.0,
                'price_unit': product.lst_price,
            })]

    def action_confirm(self):
        self.ensure_one()
        if self.state == 'done' and self.invoice_id:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Invoice'),
                'res_model': 'account.move',
                'view_mode': 'form',
                'res_id': self.invoice_id.id,
                'target': 'current',
            }
        if not self.line_ids:
            raise UserError(_('Add at least one product.'))

        config = self.env['quick.sale.config'].get_config(self.env)
        partner = self.partner_id or config.default_partner_id
        if not partner:
            raise UserError(_('Select a customer.'))

        company = self.env.company
        invoice_lines = []
        stock_lines = []
        for line in self.line_ids:
            if line.quantity <= 0:
                raise ValidationError(_('Quantity must be greater than zero.'))
            price = line.price_unit if config.allow_price_edit else line.product_id.lst_price
            if price < 0 or line.discount < 0 or line.discount > 100:
                raise ValidationError(_('Check the price and discount.'))
            taxes = line.product_id.taxes_id.filtered(lambda tax: tax.company_id == company)
            invoice_lines.append((0, 0, {
                'product_id': line.product_id.id,
                'name': line.product_id.display_name,
                'quantity': line.quantity,
                'price_unit': price,
                'discount': line.discount,
                'tax_ids': [(6, 0, taxes.ids)],
            }))
            if line.product_id.type == 'consu':
                if line.product_id.is_storable and line.quantity > line.available_qty:
                    raise UserError(_('%s has only %s available.') % (line.product_id.display_name, line.available_qty))
                stock_lines.append(line)

        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': partner.id,
            'invoice_date': fields.Date.context_today(self),
            'invoice_origin': 'Quick Sale',
            'invoice_line_ids': invoice_lines,
        })
        invoice.action_post()

        picking = False
        if stock_lines:
            picking_type = self.env['stock.picking.type'].search([
                ('code', '=', 'outgoing'),
                ('warehouse_id.company_id', '=', company.id),
            ], limit=1)
            if not picking_type or not picking_type.default_location_src_id or not picking_type.default_location_dest_id:
                raise UserError(_('Configure an outgoing operation type first.'))
            src_location = picking_type.warehouse_id.lot_stock_id or picking_type.default_location_src_id
            dest_location = picking_type.default_location_dest_id
            picking = self.env['stock.picking'].create({
                'picking_type_id': picking_type.id,
                'partner_id': partner.id,
                'location_id': src_location.id,
                'location_dest_id': dest_location.id,
                'origin': invoice.name,
                'move_ids': [(0, 0, {
                    'product_id': line.product_id.id,
                    'product_uom': line.product_id.uom_id.id,
                    'product_uom_qty': line.quantity,
                    'location_id': src_location.id,
                    'location_dest_id': dest_location.id,
                }) for line in stock_lines],
            })
            picking.action_confirm()
            picking.action_assign()
            for move in picking.move_ids:
                move.quantity = move.product_uom_qty
                move.move_line_ids.picked = True
                move.picked = True
            picking.with_context(
                skip_backorder=True,
                skip_sms=True,
                skip_expired=True,
                picking_ids_not_to_backorder=picking.ids,
            ).button_validate()

        if config.auto_payment and invoice.amount_residual > 0:
            if not config.default_journal_id:
                raise UserError(_('Set a cash or bank journal in configuration.'))
            payment_register = self.env['account.payment.register'].with_context(
                active_model='account.move',
                active_ids=invoice.ids,
            ).create({
                'journal_id': config.default_journal_id.id,
                'amount': invoice.amount_residual,
            })
            payment_register._create_payments()

        self.write({
            'state': 'done',
            'invoice_id': invoice.id,
            'picking_id': picking.id if picking else False,
        })

        return {
            'type': 'ir.actions.act_window',
            'name': _('Invoice'),
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': invoice.id,
            'target': 'current',
        }


class QuickSaleEntryLine(models.Model):
    _name = 'quick.sale.entry.line'
    _description = 'Quick Sale Entry Line'

    entry_id = fields.Many2one('quick.sale.entry', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Product', required=True, domain=[('sale_ok', '=', True)])
    quantity = fields.Float(default=1.0, required=True)
    price_unit = fields.Float(string='Price', digits='Product Price')
    discount = fields.Float(default=0.0)
    available_qty = fields.Float(string='Available Stock', compute='_compute_available_qty')
    subtotal = fields.Float(string='Subtotal', compute='_compute_subtotal', store=True)

    @api.depends('product_id')
    def _compute_display_name(self):
        for line in self:
            line.display_name = line.product_id.display_name or 'Line'

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.price_unit = self.product_id.lst_price

    @api.depends('product_id')
    def _compute_available_qty(self):
        for line in self:
            line.available_qty = line.product_id.qty_available if line.product_id else 0.0

    @api.depends('quantity', 'price_unit', 'discount')
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.quantity * line.price_unit * (1.0 - (line.discount or 0.0) / 100.0)
