# -*- coding: utf-8 -*-
###############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Gee Paul Joby (<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU AFFERO
#    GENERAL PUBLIC LICENSE (AGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU AFFERO GENERAL PUBLIC LICENSE (AGPL v3) for more details.
#
#    You should have received a copy of the GNU AFFERO GENERAL PUBLIC LICENSE
#    (AGPL v3) along with this program.
###############################################################################
from odoo.tests.common import TransactionCase

class TestIrUiMenu(TransactionCase):
    """Test cases for ir.ui.menu."""

    def setUp(self):
        """Set up test data."""
        super().setUp()
        self.menu_z = self.env['ir.ui.menu'].create({
            'name': 'Zebra Menu Test',
        })
        self.menu_a = self.env['ir.ui.menu'].create({
            'name': 'Alpha Menu Test',
        })
        self.menu_m = self.env['ir.ui.menu'].create({
            'name': 'Monkey Menu Test',
        })

    def test_ir_ui_menu_order(self):
        """Test if the order of ir.ui.menu is based on name"""
        model = self.env['ir.ui.menu']
        self.assertEqual(model._order, 'name', "The order of ir.ui.menu should be 'name'")

    def test_menu_ascending(self):
        """Test if menu_ascending correctly sets sequences based on alphabetical order"""
        self.env['ir.ui.menu'].menu_ascending()

        # Verify sequences for the created menus.
        # Since menu_ascending processes all root menus, we retrieve them and check their relative sequences.
        menu_a = self.env['ir.ui.menu'].browse(self.menu_a.id)
        menu_m = self.env['ir.ui.menu'].browse(self.menu_m.id)
        menu_z = self.env['ir.ui.menu'].browse(self.menu_z.id)

        self.assertLess(
            menu_a.sequence, menu_m.sequence,
            "Alpha Menu sequence should be less than Monkey Menu")
        self.assertLess(
            menu_m.sequence, menu_z.sequence,
            "Monkey Menu sequence should be less than Zebra Menu")

    def test_load_menus(self):
        """Test if load_menus returns root children sorted alphabetically"""
        menus = self.env['ir.ui.menu'].load_menus(False)
        children_ids = menus.get('root', {}).get('children', [])

        children_names = [menus[menu_id]['name'] for menu_id in children_ids if menu_id in menus]
        sorted_names = sorted(children_names)

        self.assertEqual(
            children_names, sorted_names,
            "Menus should be loaded in alphabetical order")
