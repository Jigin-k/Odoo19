# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    x_studio_applicant = fields.Boolean(string="Applicant")
    x_studio_approval_process = fields.Selection([("NOT STARTED", "NOT STARTED"), ("IN PROGRESS", "IN PROGRESS"), ("AUTHORIZED", "AUTHORIZED"), ("PAID", "PAID")], string="Payment approval process", default="NOT STARTED")
    x_studio_buyer = fields.Boolean(string="Buyer")
    x_studio_confirmation_date = fields.Date(string="Confirmation date")
    x_studio_description = fields.Char(string="Description")
    x_studio_edi_payment_policy = fields.Char(string="EDI Payment Policy")
    x_studio_payment_date = fields.Date(string="Payment date")
    x_studio_payment_folio = fields.Char(string="Payment folio", readonly=True)
    x_studio_receipt = fields.Many2many("stock.picking", relation="x_account_move_stock_picking_rel", column1="account_move_id", column2="stock_picking_id", string="Receipt")
    x_studio_recipient_bank_currency = fields.Many2one("res.currency", string="Recipient Bank Currency", readonly=True)
    x_studio_rfc = fields.Char(string="RFC", readonly=True)
    x_studio_sap_bill_state = fields.Selection([("Pending to post", "Pending to post"), ("Posted", "Posted")], string="SAP bill state", default="Pending to post")
    x_studio_supplier_id = fields.Char(string="Supplier ID", readonly=True)
    x_studio_tipo_de_cambio = fields.Float(string="Exchange rate", readonly=True)
    x_studio_vat = fields.Monetary(string="VAT", currency_field="currency_id")
    x_studio_vat_mxn = fields.Monetary(string="VAT MXN", currency_field="currency_id")
    x_studio_withholding = fields.Float(string="Withholding")
    x_studio_withholding_isr = fields.Float(string="Withholding ISR")
    x_studio_withholding_isr_mxn = fields.Float(string="Withholding ISR MXN")
    x_studio_withholding_iva = fields.Float(string="Withholding IVA")
    x_studio_withholding_iva_mxn = fields.Float(string="Withholding IVA MXN")
    x_studio_withholding_mxn = fields.Float(string="Withholding MXN")
