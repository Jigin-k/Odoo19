from odoo import models, fields, api, _
from odoo.fields import Command
from odoo.exceptions import UserError

class SaleOrder(models.Model):
    _inherit = 'sale.order'

    global_route_id = fields.Many2one(
        'stock.route', string="Global Route",
        domain=[('sale_selectable', '=', True)],
        help="Select a route to apply to all order lines."
    )

    @api.onchange('global_route_id')
    def _onchange_global_route_id(self):
        for line in self.order_line:
            if line.product_id and line.product_id.type != 'service':
                if self.global_route_id:
                    line.route_ids = [Command.set([self.global_route_id.id])]
                else:
                    # Clear the routes if the global route is removed
                    line.route_ids = [Command.clear()]

    def action_combine_orders(self):
        if len(self) < 2:
            raise UserError(_("Please select at least two sales orders to combine."))

        if any(order.state not in ['draft', 'sent'] for order in self):
            raise UserError(_("You can only combine sales orders that are in 'Draft' or 'Quotation Sent' state."))

        partner = self[0].partner_id
        if any(order.partner_id != partner for order in self):
            raise UserError(_("All selected sales orders must belong to the same customer."))

        company = self[0].company_id
        if any(order.company_id != company for order in self):
            raise UserError(_("All selected sales orders must belong to the same company."))

        currency = self[0].currency_id
        if any(order.currency_id != currency for order in self):
            raise UserError(_("All selected sales orders must have the same currency."))

        primary_order = self[0]
        other_orders = self - primary_order

        for order in other_orders:
            # Copy lines to the primary order
            for line in order.order_line:
                line.copy(default={'order_id': primary_order.id})

            # Log a message for traceability
            primary_order.message_post(body=_("Combined with order %s") % order.name)
            order.message_post(body=_("Combined into order %s") % primary_order.name)

            # Cancel the original order
            order.action_cancel()

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': primary_order.id,
            'view_mode': 'form',
            'target': 'current',
        }
