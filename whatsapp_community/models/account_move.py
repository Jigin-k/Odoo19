# -*- coding: utf-8 -*-
from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_post(self):
        res = super().action_post()
        if "wacloud.automation.rule" in self.env:
            for move in self.filtered(lambda m: m.is_sale_document()):
                self.env["wacloud.automation.rule"].sudo()._trigger_automated_message(
                    "invoice_post", move, move.partner_id
                )
        return res
