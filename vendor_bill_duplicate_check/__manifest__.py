{
    'name': 'Vendor Bill Duplicate Check',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'summary': 'Find and prevent vendor bills with duplicate references',
    'description': """Check vendor bill references and prevent duplicate bills from being posted.""",
    'depends': ['account'],
    'data': [
        'views/account_move_views.xml',
    ],
    'license': 'LGPL-3',
    'installable': True,
    'application': False,
}
