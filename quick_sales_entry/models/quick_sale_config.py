from odoo import fields, models


class QuickSaleConfig(models.Model):
    _name = 'quick.sale.config'
    _description = 'Quick Sale Configuration'

    name = fields.Char(default='Quick Sale', required=True)
    default_partner_id = fields.Many2one('res.partner', string='Default Customer')
    default_journal_id = fields.Many2one(
        'account.journal', string='Cash / Bank Journal',
        domain="[('type', 'in', ('cash', 'bank'))]",
    )
    auto_payment = fields.Boolean(default=True)
    allow_price_edit = fields.Boolean(default=True)

    @classmethod
    def get_config(cls, env):
        config = env['quick.sale.config'].search([], limit=1)
        if not config:
            config = env['quick.sale.config'].create({'name': 'Quick Sale'})
        return config
