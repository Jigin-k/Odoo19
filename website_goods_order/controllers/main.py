import json
import math

from odoo import Command, http
from odoo.http import request
from werkzeug.exceptions import Forbidden, NotFound
from werkzeug.utils import redirect


class WebsiteGoodsOrderController(http.Controller):

    def _check_sales_user(self):
        if not request.env.user.has_group('sales_team.group_sale_salesman'):
            raise Forbidden()

    def _get_page_values(self, error=None, cart=None, customer_id=None):
        products = request.env['product.product'].search([
            ('type', '=', 'consu'),
        ])
        customers = request.env['res.partner'].search([
            '|',
            ('customer_rank', '>', 0),
            ('commercial_partner_id.customer_rank', '>', 0),
            ('active', '=', True),
        ])
        return {
            'products': products,
            'customers': customers,
            'error': error,
            'initial_cart': json.dumps(cart or {}),
            'selected_customer_id': customer_id,
            'company_currency': request.env.company.currency_id,
        }

    @http.route('/goods/order', type='http', auth='user', website=True, methods=['GET'])
    def goods_order_page(self, **kwargs):
        self._check_sales_user()
        return request.render(
            'website_goods_order.goods_order_page', self._get_page_values()
        )

    @http.route('/goods/order/create', type='http', auth='user', website=True,
                methods=['POST'], csrf=True)
    def create_goods_order(self, **post):
        self._check_sales_user()
        cart = {}
        error = None
        try:
            raw_cart = json.loads(post.get('cart_json') or '{}')
            if not isinstance(raw_cart, dict):
                raise ValueError
            for product_id, quantity in raw_cart.items():
                product_id = int(product_id)
                quantity = float(quantity)
                if quantity <= 0 or not math.isfinite(quantity):
                    raise ValueError
                cart[product_id] = quantity
        except (TypeError, ValueError, json.JSONDecodeError):
            error = 'The selected products or quantities are invalid.'

        if not error and not cart:
            error = 'Select at least one product before creating a sales order.'

        products = request.env['product.product'].browse(list(cart)).exists() if cart else request.env['product.product']
        eligible_products = products.filtered(
            lambda product: product.type == 'consu'
        )
        if not error and len(eligible_products) != len(cart):
            error = 'One or more selected products are no longer available for sale.'
            available_ids = set(eligible_products.ids)
            cart = {
                product_id: quantity
                for product_id, quantity in cart.items()
                if product_id in available_ids
            }

        try:
            customer_id = int(post.get('partner_id') or 0)
        except (TypeError, ValueError):
            customer_id = 0
        customer = request.env['res.partner'].browse(customer_id).exists()
        if not error and (
            not customer
            or customer.commercial_partner_id.customer_rank <= 0
            or not customer.active
        ):
            error = 'Select a valid customer from the customer list.'

        if error:
            return request.render(
                'website_goods_order.goods_order_page',
                self._get_page_values(
                    error=error, cart=cart, customer_id=customer.id if customer else customer_id
                ),
            )

        order_lines = [
            Command.create({
                'product_id': product.id,
                'product_uom_qty': cart[product.id],
            })
            for product in eligible_products
        ]
        order = request.env['sale.order'].create({
            'partner_id': customer.id,
            'order_line': order_lines,
        })
        return redirect(f'/goods/order/confirmation/{order.id}', code=303)

    @http.route('/goods/order/confirmation/<int:order_id>', type='http', auth='user',
                website=True, methods=['GET'])
    def goods_order_confirmation(self, order_id, **kwargs):
        self._check_sales_user()
        order = request.env['sale.order'].browse(order_id).exists()
        if not order:
            raise NotFound()
        return request.render(
            'website_goods_order.goods_order_confirmation', {'order': order}
        )
