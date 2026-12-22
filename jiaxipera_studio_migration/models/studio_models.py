# -*- coding: utf-8 -*-
from odoo import api, fields, models

class ApprovalRequest(models.Model):
    _inherit = 'approval.request'

    x_studio_fecha_lmite = fields.Datetime(string='Fecha límite', related='date')
    x_studio_brief_description = fields.Char(string='Brief description')
    x_studio_transfer_type = fields.Selection([('INTERNAL TRANSFER', 'INTERNAL TRANSFER'), ('FORWARD TRANSACTION', 'FORWARD TRANSACTION'), ('SPOT CHANGE', 'SPOT CHANGE')], string='Transfer type')
    x_studio_currency = fields.Many2one('res.currency', string='Currency')
    x_studio_paid = fields.Boolean(string='Paid')

class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    x_studio_criterio_de_compra = fields.Char(string='Criterio de compra')
    x_studio_justificacin_de_no_alternativas = fields.Char(string='Justificación de no alternativas')
    x_studio_aprobaciones = fields.Many2many('approval.request', string='Aprobaciones', relation='x_approval_request_purchase_order_rel')
    x_studio_approval_source = fields.Many2one('approval.request', string='Approval source')
    x_studio_brief_description_1 = fields.Char(string='Brief Description')

class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    x_studio_precio_unitario_proveedor = fields.Monetary(string='Precio unitario proveedor', currency_field='currency_id')
    x_studio_solicitante = fields.Many2one('hr.employee', string='Solicitante')
    x_studio_pending_qty = fields.Float(string='Pending qty')
    x_studio_pending_value = fields.Monetary(string='Pending value', currency_field='currency_id')

class AccountMove(models.Model):
    _inherit = 'account.move'

    x_studio_sap_bill_state = fields.Selection([('Pending to post', 'Pending to post'), ('Posted', 'Posted')], string='SAP bill state', default='Pending to post')
    x_studio_description = fields.Char(string='Description')
    x_studio_approval_process = fields.Selection([('NOT STARTED', 'NOT STARTED'), ('IN PROGRESS', 'IN PROGRESS'), ('AUTHORIZED', 'AUTHORIZED'), ('PAID', 'PAID')], string='Payment approval process', default='NOT STARTED')
    x_studio_confirmation_date = fields.Date(string='Confirmation date')
    x_studio_withholding = fields.Float(string='Withholding')
    x_studio_withholding_isr = fields.Float(string='Withholding ISR')
    x_studio_withholding_iva = fields.Float(string='Withholding IVA')
    x_studio_withholding_mxn = fields.Float(string='Withholding MXN')
    x_studio_withholding_isr_mxn = fields.Float(string='Withholding ISR MXN')
    x_studio_withholding_iva_mxn = fields.Float(string='Withholding IVA MXN')
    x_studio_receipt = fields.Many2many('stock.picking', string='Receipt', relation='x_account_move_stock_picking_rel')
    x_studio_tipo_de_cambio = fields.Float(string='Exchange rate')
    x_studio_applicant = fields.Boolean(string='Applicant')
    x_studio_supplier_id = fields.Char(string='Supplier ID', related='partner_id.x_studio_supplier_id')
    x_studio_rfc = fields.Char(string='RFC', related='partner_id.vat')
    x_studio_payment_folio = fields.Char(string='Payment folio')
    x_studio_payment_date = fields.Date(string='Payment date')
    x_studio_vat = fields.Monetary(string='VAT', currency_field='currency_id')
    x_studio_vat_mxn = fields.Monetary(string='VAT MXN', currency_field='currency_id')
    x_studio_buyer = fields.Boolean(string='Buyer')
    x_studio_edi_payment_policy = fields.Char(string='EDI Payment Policy')
    x_studio_recipient_bank_currency = fields.Many2one('res.currency', string='Recipient Bank Currency', related='partner_bank_id.currency_id')

class ResPartner(models.Model):
    _inherit = 'res.partner'

    x_studio_supplier_id = fields.Char(string='Supplier ID')
    x_studio_repse = fields.One2many('x_repse', 'x_studio_contacto', string='REPSE')

class XRepse(models.Model):
    _name = 'x_repse'
    _description = 'REPSE'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    x_name = fields.Char(string='Descripción')
    x_active = fields.Boolean(string='Activo', default=True)
    x_studio_date = fields.Date(string='Fecha')
    x_studio_date_stop = fields.Datetime(string='Fecha de finalización')
    x_studio_date_start = fields.Datetime(string='Fecha de inicio')
    x_studio_sequence = fields.Integer(string='Secuencia', default=10)
    x_studio_tag_ids = fields.Many2many('x_repse_tag', string='Etiquetas', relation='x_repse_tag_rel')
    x_studio_contacto = fields.Many2one('res.partner', string='Contacto')
    x_studio_es_proveedor_de_servicios_especializados = fields.Boolean(string='Es proveedor de servicios especializados')
    x_studio_inscripcion_en_el_repse = fields.Boolean(string='Inscripcion en el REPSE')
    x_studio_cfdi_de_nomina_de_los_trabajadores_del_servicio = fields.Boolean(string='CFDI de nomina de los trabajadores del servicio')
    x_studio_declaracin_y_pago_de_isr_por_retencin_del_mes = fields.Boolean(string='Declaración y Pago de ISR por retención del mes')
    x_studio_declaracin_y_pago_del_iva_del_mes = fields.Boolean(string='Declaración y Pago del IVA del mes')
    x_studio_pago_mensual_de_imss_e_infonavit_en_planta = fields.Boolean(string='Pago mensual de IMSS e INFONAVIT en planta')
    x_studio_opinin_de_cumplimiento_positiva_mensual_ante_el_sat = fields.Boolean(string='Opinión de cumplimiento POSITIVA mensual ante el SAT')
    x_studio_opinin_de_cumplimiento_positiva_mensual_ante_el_imss = fields.Boolean(string='Opinión de cumplimiento POSITIVA mensual ante el IMSS')
    x_studio_opinin_de_cumplimiento_positiva_mensual_de_infonavit = fields.Boolean(string='Opinión de cumplimiento POSITIVA mensual de INFONAVIT')
    x_studio_acuse_de_cumplimiento_cuatrimestral_imss_e_infonavit = fields.Boolean(string='Acuse de cumplimiento cuatrimestral IMSS e INFONAVIT')
    x_studio_bitcoras_y_documentos_que_prueben_el_servicio = fields.Boolean(string='Bitácoras y documentos que prueben el servicio')

class XRepseTag(models.Model):
    _name = 'x_repse_tag'
    _description = 'REPSE Tags'

    x_name = fields.Char(string='Nombre')
    x_color = fields.Integer(string='Color')

class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    x_studio_cuentas_analiticas = fields.Many2many('account.analytic.account', string='Cuentas analiticas', relation='x_account_analytic_account_hr_employee_rel')

class AccountPayment(models.Model):
    _inherit = 'account.payment'

    x_studio_internal_payment_type = fields.Selection([('NORMAL TRANSFER', 'NORMAL TRANSFER'), ('CHECK', 'CHECK'), ('PREPAYMENT TRANSFER', 'PREPAYMENT TRANSFER')], string='Internal payment type', default='NORMAL TRANSFER')
    x_studio_approval_request = fields.Many2one('approval.request', string='Approval request')
    x_studio_bank_account = fields.Many2one('account.account', string='Bank account', related='journal_id.default_account_id')
    x_studio_adjunto_voucher = fields.Boolean(string='Adjunto voucher?')
    x_studio_cfdi_de_pago = fields.Boolean(string='CFDI de pago')

class MailActivity(models.Model):
    _inherit = 'mail.activity'

    x_studio_vendor_name = fields.Char(string='Vendor name')
    x_studio_general_description = fields.Char(string='General description')
    x_studio_transaction_currency = fields.Many2one('res.currency', string='Transaction currency')
    x_studio_total_amount = fields.Monetary(string='Total amount', currency_field='x_studio_transaction_currency')
