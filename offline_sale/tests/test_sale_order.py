# -*- coding: utf-8 -*-
################################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>).
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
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
#    If not, see <http://www.gnu.org/licenses/>.
#
################################################################################
from odoo.tests.common import TransactionCase
from odoo.exceptions import UserError
import json

class TestOfflineSaleOrder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super(TestOfflineSaleOrder, cls).setUpClass()
        cls.partner = cls.env['res.partner'].create({
            'name': 'Test Partner',
            'phone': '+1234567890',
            'email': 'test@example.com'
        })
        cls.product = cls.env['product.product'].create({
            'name': 'Test Offline Product',
            'list_price': 100.0,
            'type': 'consu',
        })
        cls.tax = cls.env['account.tax'].create({
            'name': 'Test Tax 10%',
            'amount': 10.0,
            'amount_type': 'percent',
        })
        cls.journal = cls.env['account.journal'].search([('type', '=', 'bank')], limit=1)
        if not cls.journal:
            cls.journal = cls.env['account.journal'].create({
                'name': 'Test Bank Journal',
                'type': 'bank',
                'code': 'TBJ'
            })

    def test_prepare_offline_partner_vals(self):
        data = {
            'name': 'New Offline Partner',
            'phone': '0987654321',
            'email': 'offline@example.com'
        }
        vals = self.env['sale.order']._prepare_offline_partner_vals(data)
        self.assertEqual(vals['name'], 'New Offline Partner')
        self.assertEqual(vals['phone'], '0987654321')

    def test_get_or_create_offline_partner_existing(self):
        partner_result = self.env['sale.order']._get_or_create_offline_partner(
            self.partner.id,
            {'name': 'Test Partner Updated', 'phone': '+1234567890', 'email': 'test@example.com'}
        )
        partner_id = partner_result.id if hasattr(partner_result, 'id') else partner_result
        self.assertEqual(partner_id, self.partner.id)
        # Verify it maybe updated the partner if needed, though get_or_create might just return ID
        
    def test_get_or_create_offline_partner_new(self):
        partner_result = self.env['sale.order']._get_or_create_offline_partner(
            "offline_123",
            {'name': 'Created Partner', 'phone': '333', 'email': 'created@abc.com'}
        )
        new_partner = partner_result if hasattr(partner_result, 'id') else self.env['res.partner'].browse(partner_result)
        self.assertTrue(new_partner.exists())
        self.assertEqual(new_partner.name, 'Created Partner')

    def test_create_from_offline(self):
        orders_data = [{
            'uid': 'tmp_order_1',
            'partner_id': self.partner.id,
            'state': 'confirmed',
            'date_order': '2026-06-11 10:00:00',
            'lines': [
                {
                    'product_id': self.product.id,
                    'qty': 1,
                    'price_unit': 100.0,
                    'discount': 0.0,
                    'tax_ids': [self.tax.id]
                }
            ],
            'amount_paid': 110.0,
            'backend_note': 'Test offline note'
        }]
        
        result = self.env['sale.order'].create_from_offline(orders_data, [])
        orders_result = result.get('orders', [])
        self.assertEqual(len(orders_result), 1)
        self.assertEqual(orders_result[0]['uid'], 'tmp_order_1')
        self.assertEqual(orders_result[0].get('status'), 'created', orders_result[0].get('message'))
        
        # Check order creation
        order_id = orders_result[0]['id']
        order = self.env['sale.order'].browse(order_id)
        self.assertTrue(order.exists())
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.offline_uid, 'tmp_order_1')
        self.assertEqual(order.partner_id.id, self.partner.id)
        
        messages = order.message_ids.mapped('body')
        self.assertTrue(any('Test offline note' in m for m in messages if m))
        
    def test_get_offline_data(self):
        data = self.env['sale.order'].get_offline_data()
        self.assertIn('products', data)
        self.assertIn('partners', data)
        self.assertIn('taxes', data)
        
    def test_get_pending_sale_orders(self):
        # Create a pending order
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {
                'product_id': self.product.id,
                'product_uom_qty': 1,
                'price_unit': 100.0,
            })]
        })
        order.action_confirm()
        
        pending_orders = self.env['sale.order'].get_pending_sale_orders()
        self.assertTrue(any(o['id'] == order.id for o in pending_orders))
