from datetime import timedelta

from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    @api.model_create_multi
    def create(self, vals_list):
        today = fields.Date.context_today(self)
        for vals in vals_list:
            # Preserve a date supplied by the caller, including an explicit False.
            if 'validity_date' in vals:
                continue

            company = self.env['res.company'].browse(
                vals.get('company_id') or self.env.company.id
            )
            validity_days = company.quotation_validity_days
            if validity_days > 0:
                vals['validity_date'] = today + timedelta(days=validity_days)

        return super().create(vals_list)
