# -*- coding: utf-8 -*-
from odoo import fields, models


class MailActivity(models.Model):
    _inherit = "mail.activity"

    x_studio_general_description = fields.Char(string="General description")
    x_studio_total_amount = fields.Monetary(string="Total amount", currency_field="x_studio_transaction_currency")
    x_studio_transaction_currency = fields.Many2one("res.currency", string="Transaction currency")
    x_studio_vendor_name = fields.Char(string="Vendor name")
