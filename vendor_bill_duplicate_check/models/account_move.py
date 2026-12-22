from odoo import _, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _find_duplicate_vendor_bills(self):
        self.ensure_one()
        if self.move_type != 'in_invoice' or not self.ref or not self.partner_id:
            return self.env['account.move']

        return self.search([
            ('id', '!=', self.id),
            ('move_type', '=', 'in_invoice'),
            ('partner_id', '=', self.partner_id.id),
            ('company_id', '=', self.company_id.id),
            ('ref', '=', self.ref),
        ])

    def action_check_duplicate_vendor_bill(self):
        self.ensure_one()
        if self.move_type != 'in_invoice':
            raise UserError(_('Duplicate checks are available for vendor bills only.'))
        if not self.ref:
            raise UserError(_('Enter a vendor reference before checking for duplicates.'))

        duplicates = self._find_duplicate_vendor_bills()
        if duplicates:
            names = ', '.join(duplicates.mapped('display_name'))
            raise UserError(_('Possible duplicate vendor bill found: %s', names))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Duplicate Check'),
                'message': _('No duplicate vendor bill was found.'),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_post(self):
        bills = self.filtered(lambda move: move.move_type == 'in_invoice')
        for bill in bills:
            duplicates = bill._find_duplicate_vendor_bills()
            if duplicates:
                names = ', '.join(duplicates.mapped('display_name'))
                raise UserError(_(
                    'Cannot post %(bill)s because another vendor bill has the same '
                    'vendor and reference: %(duplicates)s',
                    bill=bill.display_name,
                    duplicates=names,
                ))
        return super().action_post()
