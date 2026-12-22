# -*- coding: utf-8 -*-
from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def button_validate(self):
        res = super().button_validate()
        if "wacloud.automation.rule" in self.env:
            for picking in self.filtered(lambda p: p.state == "done"):
                self.env["wacloud.automation.rule"].sudo()._trigger_automated_message(
                    "delivery_done", picking, picking.partner_id
                )
        return res
