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
{
    'name': 'AI Accounting for Community',
    'version': '19.0.1.0.0',
    'category': 'Accounting',
    'summary': """AI-powered accounting assistant for Odoo 19 Community:
     Explain journal entries, smart labels, vendor bill capture,
     receipt snapping, and Ask Your Books chat — powered by OpenAI,
     Anthropic, and Google Gemini.""",
    'description': """
AI Accounting for Community adds five AI features on top of the
base_accounting_kit module:

1. Explain This Entry — plain-language explanations of journal entries
2. Smart Entry Label — AI-suggested reference labels matching your journal style
3. AI Vendor Bill Capture — upload PDF/image bills, AI creates draft vendor bills
4. Receipt-to-Expense Snap — snap receipts, AI suggests expense account
5. Ask Your Books — conversational AI chat over your own accounting data

Supports OpenAI (GPT-4o), Anthropic (Claude), and Google Gemini providers.
API keys are stored encrypted. AI never posts — draft only, always.
""",
    'author': 'Cybrosys Techno Solutions',
    'company': 'Cybrosys Techno Solutions',
    'maintainer': 'Cybrosys Techno Solutions',
    'website': 'https://www.cybrosys.com',
    'depends': ['base_accounting_kit', 'mail'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ai_system_prompt_data.xml',
        'data/cron.xml',
        'views/ai_engine_views.xml',
        'views/ai_system_prompt_views.xml',
        'views/ai_usage_log_views.xml',
        'views/ai_document_import_views.xml',
        'views/ai_chat_views.xml',
        'views/account_move_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
        'wizard/ai_explain_wizard_views.xml',
    ],
    'external_dependencies': {
        'python': ['cryptography', 'requests'],
    },
    'assets': {
        'web.assets_backend': [
            'accounting_ai_community/static/src/scss/accounting_ai.scss',
            'accounting_ai_community/static/src/js/confidence_widget.js',
            'accounting_ai_community/static/src/js/chat_action.js',
            'accounting_ai_community/static/src/js/usage_dashboard.js',
            'accounting_ai_community/static/src/xml/confidence_widget.xml',
            'accounting_ai_community/static/src/xml/chat_action.xml',
            'accounting_ai_community/static/src/xml/usage_dashboard.xml',
        ],
    },
    'license': 'LGPL-3',
    'images': ['static/description/banner.png'],
    'installable': True,
    'auto_install': False,
    'application': True,
}
