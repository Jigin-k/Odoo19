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
    'name': 'WhatsApp Integration for Community',
    'version': '19.0.1.0.0',
    'category': 'Discuss/Productivity',
    'summary': 'Two-way WhatsApp via Meta Cloud API: send from chatter, '
               'shared Discuss inbox, templates, payment reminders, chatbot.',
    'description': """
WhatsApp Cloud API Connector (Community)
=========================================
Connects Odoo 19 Community directly to Meta's WhatsApp Cloud API (no
third-party BSP). Per-company accounts, two-way messaging through a shared
Discuss inbox, template management with Meta approval tracking, payment
reminders for overdue invoices, a no-code chatbot, and cost analytics.
""",
    'author': 'Cybrosys Techno Solutions',
    'company': 'Cybrosys Techno Solutions',
    'maintainer': 'Cybrosys Techno Solutions',
    'website': 'https://www.cybrosys.com',
    'license': 'LGPL-3',
    'depends': ['base', 'base_setup', 'mail', 'contacts', 'sale', 'account', 'stock', 'purchase', 'crm'],
    'external_dependencies': {
        'python': ['cryptography', 'requests'],
    },
    'data': [
        'security/whatsapp_community_groups.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'wizards/wacloud_send_wizard_views.xml',
        'views/wacloud_account_views.xml',
        'views/wacloud_template_views.xml',
        'views/wacloud_message_views.xml',
        'views/wacloud_conversation_views.xml',
        'views/wacloud_broadcast_views.xml',
        'views/wacloud_reminder_views.xml',
        'views/wacloud_bot_views.xml',
        'views/wacloud_bot_menu_views.xml',
        'views/wacloud_automation_views.xml',
        'views/wacloud_crm_views.xml',
        'views/res_config_settings_views.xml',
        'views/wacloud_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'whatsapp_community/static/src/css/whatsapp_ui.css',
            'whatsapp_community/static/src/js/whatsapp_ui/whatsapp_app.xml',
            'whatsapp_community/static/src/js/whatsapp_ui/whatsapp_app.js',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
    'images': ['static/description/banner.jpg'],
}
