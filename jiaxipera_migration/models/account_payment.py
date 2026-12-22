# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    x_studio_adjunto_voucher = fields.Boolean(string="Adjunto voucher?")
    x_studio_approval_request = fields.Many2one("approval.request", string="Approval request")
    x_studio_bank_account = fields.Many2one("account.account", string="Bank account", readonly=True)
    x_studio_cfdi_de_pago = fields.Boolean(string="CFDI de pago")
    x_studio_internal_payment_type = fields.Selection([("NORMAL TRANSFER", "NORMAL TRANSFER"), ("CHECK", "CHECK"), ("PREPAYMENT TRANSFER", "PREPAYMENT TRANSFER")], string="Internal payment type", default="NORMAL TRANSFER")
