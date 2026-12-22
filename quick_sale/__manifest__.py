{
    "name": "Quick Sales Entry",
    "version": "19.0.1.0.0",
    "category": "Sales",
    "depends": ["account", "stock"],
    "data": [
        "data/partner.xml",
        "views/views.xml",
    ],
    "assets": {
        "web.assets_backend": ["quick_sale/static/src/*"],
    },
    "application": True,
    "license": "LGPL-3",
}
