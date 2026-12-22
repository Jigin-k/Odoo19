# -*- coding: utf-8 -*-
from odoo import fields, models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    x_studio_approval_source = fields.Many2one("approval.request", string="Approval source")
    x_studio_aprobaciones = fields.Many2many("approval.request", relation="x_approval_request_purchase_order_rel", column1="purchase_order_id", column2="approval_request_id", string="Aprobaciones")
    x_studio_brief_description_1 = fields.Char(string="Brief Description")
    x_studio_criterio_de_compra = fields.Char(string="Criterio de compra ")
    x_studio_justificacin_de_no_alternativas = fields.Char(string="Justificación de no alternativas")
