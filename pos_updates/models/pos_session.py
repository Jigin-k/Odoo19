from odoo import Command, _, fields, models
from odoo.exceptions import UserError


class PosSession(models.Model):
    _inherit = 'pos.session'

    def get_closing_control_data(self):
        data = super().get_closing_control_data()
        journal = self.config_id.branch_transfer_journal_id
        data['branch_transfer_journal_id'] = journal.id
        data['branch_transfer_journal_name'] = journal.name
        return data

    def create_branch_transfer(self, amount):
        """Record a manual cash transfer from this shop's cash register to the
        branch transfer journal configured on the session's PoS config."""
        self.ensure_one()
        if self.currency_id.compare_amounts(amount, 0) <= 0:
            return {'successful': False}

        journal = self.config_id.branch_transfer_journal_id
        if not journal:
            raise UserError(_("No branch transfer journal is configured for this Point of Sale."))
        if not journal.default_account_id:
            raise UserError(_("The journal %s has no default account configured.", journal.name))
        if not self.cash_journal_id or not self.cash_journal_id.default_account_id:
            raise UserError(_("This session has no cash account to transfer from."))
        if journal.default_account_id == self.cash_journal_id.default_account_id:
            raise UserError(_(
                "The Branch Transfer Journal (%(journal)s) uses the same account as this "
                "shop's own cash journal (%(cash_journal)s). Configure a Branch Transfer "
                "Journal that points to a different account (e.g. the Main Branch's own cash "
                "or bank account) so the transfer actually moves money between accounts.",
                journal=journal.name, cash_journal=self.cash_journal_id.name,
            ))

        move = self.env['account.move'].create({
            'journal_id': self.cash_journal_id.id,
            'date': fields.Date.context_today(self),
            'ref': _("Cash transfer to %(journal)s (%(session)s)", journal=journal.name, session=self.name),
            'line_ids': [
                Command.create({
                    'account_id': journal.default_account_id.id,
                    'debit': amount,
                    'credit': 0.0,
                }),
                Command.create({
                    'account_id': self.cash_journal_id.default_account_id.id,
                    'debit': 0.0,
                    'credit': amount,
                }),
            ],
        })
        move._post()
        self.message_post(body=_("Transferred %(amount)s to %(journal)s.", amount=amount, journal=journal.name))
        return {'successful': True, 'move_id': move.id}
