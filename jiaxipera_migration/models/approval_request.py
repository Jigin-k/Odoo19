# -*- coding: utf-8 -*-
from odoo import fields, models


class ApprovalRequest(models.Model):
    _inherit = "approval.request"

    x_studio_brief_description = fields.Char(string="Brief description ")
    x_studio_currency = fields.Many2one("res.currency", string="Currency")
    x_studio_fecha_lmite = fields.Datetime(string="Fecha límite", readonly=True)
    x_studio_paid = fields.Boolean(string="Paid")
    x_studio_transfer_type = fields.Selection([("INTERNAL TRANSFER", "INTERNAL TRANSFER"), ("FORWARD TRANSACTION", "FORWARD TRANSACTION"), ("SPOT CHANGE", "SPOT CHANGE")], string="Transfer type")
