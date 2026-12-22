from odoo import fields, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    # Deliberately this module's own fields rather than depending on the
    # `delivery`/`stock_delivery` modules' carrier_tracking_ref - keeps
    # shopify_connector's own dependencies at just sale_management/stock
    # (see __manifest__.py) regardless of whether a given Odoo instance
    # has carrier/shipping integration installed at all.
    shopify_tracking_number = fields.Char(
        string="Shopify Tracking Number",
        copy=False,
        help="Filled in before validating this delivery so the app can "
        "pass it along when marking the linked Shopify order fulfilled. "
        "Leave empty to fulfill without tracking info.",
    )
    shopify_tracking_company = fields.Char(
        string="Shopify Tracking Company",
        copy=False,
        help="e.g. UPS, FedEx, DHL - shown to the customer in Shopify's "
        "shipping notification alongside the tracking number.",
    )
