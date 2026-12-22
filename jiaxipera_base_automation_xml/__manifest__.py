# -*- coding: utf-8 -*-
{
    'name': 'Jiaxipera Automation Rules Migration',
    'version': '19.0.1.0.0',
    'summary': 'Migrated Studio automation rules as base.automation and ir.actions.server XML records',
    'category': 'Tools',
    'author': 'Cybrosys Technologies',
    'license': 'LGPL-3',
    'depends': ['base', 'base_automation', 'mail', 'account', 'purchase', 'stock', 'approvals', 'web_studio'],
    'data': [
        'data/automation_rules.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
