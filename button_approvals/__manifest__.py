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
    'name': 'Button Approvals',
    'version': '19.0.1.0.0',
    'category': 'Technical',
    'summary': """Require approvals before button methods run on any model.""",
    'description': """Add configurable, multi-step approval rules that gate the
    execution of object-type button methods on any model. Enforcement is applied
    server-side by patching the targeted method, so an approval-guarded action
    cannot run until the required approvers have signed off. Rules are configured
    entirely from the UI (Settings > Technical > Button Approvals) with no code
    changes required.""",
    'author': 'Cybrosys Techno Solutions',
    'company': 'Cybrosys Techno Solutions',
    'maintainer': 'Cybrosys Techno Solutions',
    'website': 'https://www.cybrosys.com',
    'depends': ['web', 'mail'],
    'data': [
        'security/button_approvals_groups.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'views/button_approval_rule_views.xml',
        'views/button_approval_approver_views.xml',
        'views/button_approval_entry_views.xml',
        'views/button_approvals_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'button_approvals/static/src/button_approval/*.js',
            'button_approvals/static/src/button_approval/*.xml',
            'button_approvals/static/src/button_approval/*.scss',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
