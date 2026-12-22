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
"""ai_explain_wizard — TransientModel wizard for the Explain This Entry feature.

Zero JS: the explanation is returned as an Html field in a dialog.
The "Log to Chatter" button posts it as a chatter note with an AI marker.
"""
import re
from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import UserError


def _format_markdown_to_html(text: str) -> str:
    """Convert markdown formatting (**bold**, *italic*, newlines) into clean HTML."""
    if not text:
        return ""
    # Bold **text**
    t = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', text)
    # Italic *text*
    t = re.sub(r'\*(.*?)\*', r'<em>\1</em>', t)
    # Code `text`
    t = re.sub(r'`(.*?)`', r'<code>\1</code>', t)

    paragraphs = t.split('\n\n')
    formatted = []
    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        p = p.replace('\n', '<br/>')
        formatted.append(f'<p>{p}</p>')
    return ''.join(formatted)


class AiExplainWizard(models.TransientModel):
    """Wizard that displays an AI explanation of a journal entry."""

    _name = 'ai.explain.wizard'
    _description = 'AI Explain Entry Wizard'

    move_id = fields.Many2one(
        'account.move',
        string='Journal Entry',
        required=True,
        readonly=True,
        ondelete='cascade',
    )
    explanation = fields.Html(
        string='Explanation',
        readonly=True,
        sanitize=False,
    )
    state = fields.Selection(
        selection=[('draft', 'Generating…'), ('done', 'Done')],
        string='State',
        default='draft',
        readonly=True,
    )

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_generate(self):
        """Call the AI engine and populate the explanation field."""
        self.ensure_one()
        engine = self.env['ai.engine']._get_engine_for_feature('explain')

        move = self.move_id
        # Build context block with country + CoA localisation
        country = move.company_id.country_id.name or ''
        context_block = (
            'Country: %(country)s | Chart of Accounts: %(coa)s | '
            'Move type: %(type)s'
        ) % {
            'country': country,
            'coa': move.company_id.chart_template or 'Generic',
            'type': move.move_type,
        }

        system_prompt = self.env['ai.system.prompt']._get_prompt(
            'explain', context_block
        )
        entry_text = move._serialize_for_ai()

        messages = [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': entry_text},
        ]

        try:
            result = engine.call(
                messages,
                max_tokens=300,
                feature='explain',
                user=self.env.user,
            )
            text = result.get('text', '').strip()
        except Exception as exc:
            raise UserError(_("AI explanation failed: %s") % str(exc)) from exc

        html = _format_markdown_to_html(text)
        self.write({'explanation': html, 'state': 'done'})

    def action_log_to_chatter(self):
        """Post the explanation to the move's chatter as a note."""
        self.ensure_one()
        if not self.explanation:
            raise UserError(_("No explanation to log. Please generate first."))

        body = f'<div><p><strong>🤖 AI Explanation</strong></p>{self.explanation}</div>'

        self.move_id.message_post(
            body=Markup(body),
            message_type='comment',
            subtype_xmlid='mail.mt_note',
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Logged'),
                'message': _("Explanation posted to chatter."),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_close(self):
        """Close the wizard dialog."""
        return {'type': 'ir.actions.act_window_close'}
