from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    qs_customer_id = fields.Many2one("res.partner")
    qs_journal_id = fields.Many2one("account.journal")
    qs_auto_payment = fields.Boolean(default=True)
    qs_allow_price_edit = fields.Boolean()


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    qs_customer_id = fields.Many2one(related="company_id.qs_customer_id", readonly=False)
    qs_journal_id = fields.Many2one(related="company_id.qs_journal_id", readonly=False)
    qs_auto_payment = fields.Boolean(related="company_id.qs_auto_payment", readonly=False)
    qs_allow_price_edit = fields.Boolean(related="company_id.qs_allow_price_edit", readonly=False)
