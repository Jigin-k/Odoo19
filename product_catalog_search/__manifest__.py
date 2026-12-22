{
    'name': 'Product Catalog Search',
    'version': '19.0.1.0.0',
    'category': 'Productivity',
    'summary': 'Search and sort products by name and sales price',
    'description': """Browse products with live name search and sales price sorting.""",
    'depends': ['web'],
    'data': [
        'views/product_search_menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'product_catalog_search/static/src/js/product_search.js',
            'product_catalog_search/static/src/xml/product_search.xml',
            'product_catalog_search/static/src/scss/product_search.scss',
        ],
    },
    'license': 'LGPL-3',
    'installable': True,
    'application': True,
}
