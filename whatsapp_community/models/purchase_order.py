# -*- coding: utf-8 -*-
from odoo import models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def button_confirm(self):
        res = super().button_confirm()
        if "wacloud.automation.rule" in self.env:
            for order in self:
                self.env["wacloud.automation.rule"].sudo()._trigger_automated_message(
                    "purchase_confirm", order, order.partner_id
                )
        return res
