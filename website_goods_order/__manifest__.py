{
    'name': 'Website Goods Order',
    'version': '19.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'Create sales quotations from a website product catalog',
    'description': """Browse goods, select products and create a quotation for an existing customer.""",
    'depends': ['website', 'sale_management'],
    'data': [
        'data/website_menu.xml',
        'views/website_goods_order_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'website_goods_order/static/src/js/goods_order.js',
        ],
    },
    'license': 'LGPL-3',
    'installable': True,
    'application': False,
}
