{
    'name': 'POS Numpad Line Delete',
    'version': '19.0.1.0.0',
    'category': 'Sales/Point of Sale',
    'summary': 'Add a button to remove the selected order line from the POS numpad',
    'description': """Adds a remove-line action to the Point of Sale product screen numpad.""",
    'depends': ['point_of_sale'],
    'assets': {
        'point_of_sale._assets_pos': [
            'pos_numpad_line_delete/static/src/js/product_screen.js',
        ],
    },
    'license': 'LGPL-3',
    'installable': True,
    'application': False,
}
