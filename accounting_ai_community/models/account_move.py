# -*- coding: utf-8 -*-
#############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
"""account_move — Extends account.move with AI features.

Adds:
  - ai_import_id: link back to the ai.document.import record that created
    this bill (readonly banner shown in form view).
  - action_explain_with_ai(): opens the AI explain wizard.
  - action_suggest_label(): calls the Smart Entry Label feature and writes
    the suggestion directly to the ref field on the draft record.
"""
import json
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Label JSON schema — enforced provider-side
_LABEL_SCHEMA = {
    'type': 'object',
    'properties': {
        'label': {
            'type': 'string',
            'maxLength': 80,
        },
    },
    'required': ['label'],
}


class AccountMove(models.Model):
    """Extends account.move with AI Accounting features."""

    _inherit = 'account.move'

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------

    ai_import_id = fields.Many2one(
        'ai.document.import',
        string='Created by AI Capture',
        readonly=True,
        ondelete='set null',
        help="This bill was created by the AI Vendor Bill Capture feature.",
    )

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_explain_with_ai(self):
        """Open the AI Explain wizard for this journal entry."""
        self.ensure_one()
        wizard = self.env['ai.explain.wizard'].create({'move_id': self.id})
        wizard.action_generate()
        return {
            'type': 'ir.actions.act_window',
            'name': _('AI Explanation'),
            'res_model': 'ai.explain.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_suggest_label(self):
        """Generate a Smart Entry Label and write it to the ref field."""
        self.ensure_one()
        if self.move_type != 'entry':
            raise UserError(_(
                "Smart Entry Label is only available for manual journal entries."
            ))
        if self.state != 'draft':
            raise UserError(_("Can only suggest a label for draft entries."))

        engine = self.env['ai.engine']._get_engine_for_feature('label')
        system_prompt = self.env['ai.system.prompt']._get_prompt('label')

        # Serialize the current entry lines
        lines_text = self._serialize_for_label()

        # Fetch last 20 refs in the same journal
        recent = self.env['account.move'].search([
            ('journal_id', '=', self.journal_id.id),
            ('move_type', '=', 'entry'),
            ('state', '=', 'posted'),
            ('ref', '!=', False),
        ], limit=20, order='date desc')
        recent_refs = '\n'.join('- ' + (r.ref or '') for r in recent if r.ref)

        user_content = (
            'Entry lines:\n%(lines)s\n\n'
            'Recent labels in this journal:\n%(refs)s'
        ) % {'lines': lines_text, 'refs': recent_refs or '(none yet)'}

        messages = [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_content},
        ]

        try:
            result = engine.call(
                messages,
                json_schema=_LABEL_SCHEMA,
                feature='label',
                user=self.env.user,
            )
            label = (result.get('json') or {}).get('label', '')
            if label:
                self.ref = label[:80]
        except Exception as exc:
            raise UserError(_("AI label suggestion failed: %s") % str(exc)) from exc

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Label Suggested'),
                'message': _("AI suggested: %s") % (self.ref or '—'),
                'type': 'success',
                'sticky': False,
            },
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _serialize_for_ai(self) -> str:
        """Serialize this move for AI consumption (Explain feature).

        Returns a structured text representation capped at 60 lines.
        """
        lines = self.line_ids
        cap = 60
        serialized_lines = []
        for i, line in enumerate(lines[:cap]):
            taxes = ', '.join(line.tax_ids.mapped('name'))
            serialized_lines.append(
                '  %(acc)s | %(label)s | Dr %(debit).2f | Cr %(credit).2f%(tax)s' % {
                    'acc': '%s %s' % (line.account_id.code, line.account_id.name),
                    'label': line.name or '',
                    'debit': line.debit,
                    'credit': line.credit,
                    'tax': ' | Tax: %s' % taxes if taxes else '',
                }
            )
        remainder = len(lines) - cap
        if remainder > 0:
            extra_debit = sum(l.debit for l in lines[cap:])
            extra_credit = sum(l.credit for l in lines[cap:])
            serialized_lines.append(
                '  +%d similar lines totaling Dr %.2f / Cr %.2f' % (
                    remainder, extra_debit, extra_credit
                )
            )
        country = self.company_id.country_id.name or ''
        coa = self.company_id.chart_template or ''
        header = (
            'Journal: %(journal)s | Type: %(type)s | Date: %(date)s | '
            'Partner: %(partner)s | Ref: %(ref)s | '
            'Country: %(country)s'
        ) % {
            'journal': self.journal_id.name,
            'type': self.move_type,
            'date': str(self.date or ''),
            'partner': self.partner_id.name if self.partner_id else '—',
            'ref': self.ref or '—',
            'country': country,
        }
        return header + '\nLines:\n' + '\n'.join(serialized_lines)

    def _serialize_for_label(self) -> str:
        """Serialize lines for label suggestion."""
        parts = []
        for line in self.line_ids:
            parts.append(
                '%s %s | Dr %.2f | Cr %.2f | Partner: %s' % (
                    line.account_id.code,
                    line.account_id.name,
                    line.debit,
                    line.credit,
                    line.partner_id.name if line.partner_id else '—',
                )
            )
        return '\n'.join(parts)
