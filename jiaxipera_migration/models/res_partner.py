# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    x_studio_repse = fields.One2many("x_repse", "x_studio_contacto", string="REPSE")
    x_studio_supplier_id = fields.Char(string="Supplier ID")
