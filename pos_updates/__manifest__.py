{
    'name': 'POS Updates',
    'version': '19.0.1.0.0',
    'category': 'Point of Sale',
    'summary': 'Open the customer display directly, without the confirmation dialog',
    'description': """
POS Updates
===========
* Clicking the customer display button in the POS navbar normally opens a
  confirmation dialog asking whether to open the display on this device or
  share a QR code for another device. This module skips that dialog and opens
  the customer display directly on the same device.

* Adds an optional "Branch Transfer Journal" on the Point of Sale
  configuration. When set, the session closing screen lets the cashier
  manually enter an amount to transfer from this shop's cash register to
  that journal (e.g. the Main Branch's cash/bank journal) when closing the
  session.
    """,
    'depends': ['point_of_sale', 'sale_management', 'stock_dropshipping'],
    'data': [
        'views/pos_config_views.xml',
        'views/sale_order_views.xml',
    ],
    'assets': {
        'point_of_sale.assets_prod': [
            'pos_updates/static/src/js/navbar_patch.js',
            'pos_updates/static/src/js/closing_popup_patch.js',
            'pos_updates/static/src/xml/closing_popup_patch.xml',
        ],
        'point_of_sale.customer_display_assets': [
            'pos_updates/static/src/js/customer_display_patch.js',
        ],
    },
    'installable': True,
    'auto_install': False,
    'license': 'LGPL-3',
}
