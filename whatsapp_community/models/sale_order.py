# -*- coding: utf-8 -*-
from odoo import models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def action_confirm(self):
        res = super().action_confirm()
        if "wacloud.automation.rule" in self.env:
            for order in self:
                self.env["wacloud.automation.rule"].sudo()._trigger_automated_message(
                    "sale_order_confirm", order, order.partner_id
                )
        return res
