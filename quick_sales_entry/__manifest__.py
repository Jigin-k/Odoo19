{
    'name': 'Quick Sales Entry',
    'version': '19.0.1.0.0',
    'summary': 'Quick invoice and delivery entry',
    'depends': ['account', 'stock'],
    'data': [
        'security/ir.model.access.csv',
        'views/quick_sale_views.xml',
        'views/quick_sale_menu.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
