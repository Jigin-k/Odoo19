from odoo import fields, models


class PosConfig(models.Model):
    _inherit = 'pos.config'

    branch_transfer_journal_id = fields.Many2one(
        'account.journal',
        string="Branch Transfer Journal",
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]",
        help="When set, the session closing screen lets the cashier enter an amount to "
             "manually transfer from this shop's cash register to this journal "
             "(e.g. the Main Branch's cash or bank journal).",
    )
