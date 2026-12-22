# -*- coding: utf-8 -*-
from odoo import fields, models


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    x_studio_pending_qty = fields.Float(string="Pending qty", readonly=True)
    x_studio_pending_value = fields.Monetary(string="Pending value", currency_field="currency_id", readonly=True)
    x_studio_precio_unitario_proveedor = fields.Monetary(string="Precio unitario proveedor ", currency_field="currency_id")
    x_studio_solicitante = fields.Many2one("hr.employee", string="Solicitante")
