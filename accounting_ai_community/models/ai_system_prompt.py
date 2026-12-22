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
"""ai_system_prompt — Per-feature system prompt management.

Each of the five AI features has one record here.  The default prompt is
read-only and loaded from data XML.  Users can override it with a custom
prompt; the assembly order is: default → safety suffix → custom → context.
"""
from odoo import api, fields, models, _


# Rough token estimate: ~1 token per 4 chars (English)
def _estimate_tokens(text: str) -> int:
    """Rough token count estimate (1 token ≈ 4 chars)."""
    return max(0, len(text or '') // 4)


class AiSystemPrompt(models.Model):
    """System prompt configuration for each AI feature.

    Loaded from ``data/ai_system_prompt_data.xml`` on install.
    The ``prompt_default`` field is ``noupdate="0"`` so module upgrades can
    refresh the default prompts without destroying custom overrides.
    """

    _name = 'ai.system.prompt'
    _description = 'AI System Prompt'
    _rec_name = 'feature'
    _order = 'feature'

    FEATURE_SELECTION = [
        ('explain', 'Explain This Entry'),
        ('label', 'Smart Entry Label'),
        ('bill_capture', 'AI Vendor Bill Capture'),
        ('receipt', 'Receipt-to-Expense Snap'),
        ('chat', 'Ask Your Books'),
    ]

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------

    feature = fields.Selection(
        selection=FEATURE_SELECTION,
        string='Feature',
        required=True,
        index=True,
    )
    prompt_default = fields.Text(
        string='Default Prompt',
        readonly=True,
        help="The built-in system prompt shipped with the module.  Read-only.",
    )
    use_default = fields.Boolean(
        string='Use Default Prompt',
        default=True,
        help="When enabled, the default prompt is used.  Disable to activate "
             "your custom prompt below.",
    )
    prompt_custom = fields.Text(
        string='Custom Prompt Override',
        help="Your custom system prompt.  Active only when 'Use Default' is disabled.",
    )
    token_estimate = fields.Integer(
        string='Estimated Tokens',
        compute='_compute_token_estimate',
        store=False,
        help="Rough token count of the active prompt (1 token ≈ 4 characters).",
    )

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    @api.depends('use_default', 'prompt_default', 'prompt_custom')
    def _compute_token_estimate(self):
        """Estimate token count for the currently active prompt."""
        for rec in self:
            active = rec.prompt_default if rec.use_default else rec.prompt_custom
            rec.token_estimate = _estimate_tokens(active)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_reset_to_default(self):
        """Reset custom prompt and re-enable the default."""
        self.ensure_one()
        self.write({'prompt_custom': False, 'use_default': True})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Reset Successful'),
                'message': _("System prompt for '%s' has been reset to default.")
                           % dict(self.FEATURE_SELECTION).get(self.feature, self.feature),
                'type': 'success',
                'sticky': False,
            },
        }

    # ------------------------------------------------------------------
    # Public helper
    # ------------------------------------------------------------------

    @api.model
    def _get_prompt(self, feature: str, context_block: str = '') -> str:
        """Return the assembled system prompt for a feature.

        Assembly order:
        1. Default (if use_default) or custom prompt
        2. Context block (runtime data appended by Python, e.g. country, CoA)

        :param feature: one of FEATURE_SELECTION keys
        :param context_block: optional runtime context appended at the end
        :returns: assembled system prompt string
        """
        record = self.search([('feature', '=', feature)], limit=1)
        if not record:
            return context_block or ''
        base = record.prompt_default if record.use_default else (
            record.prompt_custom or record.prompt_default or ''
        )
        if context_block:
            return '%s\n\n%s' % (base.strip(), context_block.strip())
        return base.strip()
