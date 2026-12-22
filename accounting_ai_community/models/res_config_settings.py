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
"""res_config_settings — AI Accounting configuration settings."""
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Extends res.config.settings with AI Accounting configuration."""

    _inherit = 'res.config.settings'

    # Chat daily token cap
    ai_chat_daily_token_cap = fields.Integer(
        string='Daily Chat Token Cap (per user)',
        default=100000,
        config_parameter='accounting_ai_community.chat_daily_token_cap',
        help="Maximum total tokens (input + output) a user may consume via "
             "Ask Your Books per day.  Set to 0 to disable the cap.",
    )
