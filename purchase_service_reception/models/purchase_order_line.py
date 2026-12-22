# -*- coding: utf-8 -*-
from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    service_reception_line_ids = fields.One2many(
        "purchase.service.reception.line", "purchase_line_id", string="Service Receptions"
    )
    qty_to_receive_service = fields.Float(
        string="Remaining to Receive",
        compute="_compute_qty_to_receive_service",
        digits="Product Unit",
    )

    @api.depends("product_qty", "qty_received", "product_id.type")
    def _compute_qty_to_receive_service(self):
        for line in self:
            if line.product_id.type == "service":
                line.qty_to_receive_service = line.product_qty - line.qty_received
            else:
                line.qty_to_receive_service = 0.0
