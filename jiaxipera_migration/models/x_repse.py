# -*- coding: utf-8 -*-
from odoo import fields, models


class XRepseTag(models.Model):
    _name = "x_repse_tag"
    _description = "REPSE Tags"
    _rec_name = "x_name"

    x_name = fields.Char(string="Nombre", required=True)
    x_color = fields.Integer(string="Color")


class XRepse(models.Model):
    _name = "x_repse"
    _description = "REPSE"
    _rec_name = "x_name"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    x_name = fields.Char(string="Descripción", required=True)
    x_active = fields.Boolean(string="Activo", default=True)
    x_studio_acuse_de_cumplimiento_cuatrimestral_imss_e_infonavit = fields.Boolean(string="Acuse de cumplimiento cuatrimestral IMSS e INFONAVIT")
    x_studio_bitcoras_y_documentos_que_prueben_el_servicio = fields.Boolean(string="Bitácoras y documentos que prueben el servicio")
    x_studio_cfdi_de_nomina_de_los_trabajadores_del_servicio = fields.Boolean(string="CFDI de nomina de los trabajadores del servicio")
    x_studio_contacto = fields.Many2one("res.partner", string="Contacto")
    x_studio_date = fields.Date(string="Fecha")
    x_studio_date_start = fields.Datetime(string="Fecha de inicio")
    x_studio_date_stop = fields.Datetime(string="Fecha de finalización")
    x_studio_declaracin_y_pago_de_isr_por_retencin_del_mes = fields.Boolean(string="Declaración y Pago de ISR por retención del mes")
    x_studio_declaracin_y_pago_del_iva_del_mes = fields.Boolean(string="Declaración y Pago del IVA del mes")
    x_studio_es_proveedor_de_servicios_especializados = fields.Boolean(string="Es proveedor de servicios especializados")
    x_studio_inscripcion_en_el_repse = fields.Boolean(string="Inscripcion en el REPSE")
    x_studio_opinin_de_cumplimiento_positiva_mensual_ante_el_imss = fields.Boolean(string="Opinión de cumplimiento POSITIVA mensual ante el IMSS")
    x_studio_opinin_de_cumplimiento_positiva_mensual_ante_el_sat = fields.Boolean(string="Opinión de cumplimiento POSITIVA mensual ante el SAT")
    x_studio_opinin_de_cumplimiento_positiva_mensual_de_infonavit = fields.Boolean(string="Opinión de cumplimiento POSITIVA mensual de INFONAVIT")
    x_studio_pago_mensual_de_imss_e_infonavit_en_planta = fields.Boolean(string="Pago mensual de IMSS e INFONAVIT en planta")
    x_studio_sequence = fields.Integer(string="Secuencia", default=10)
    x_studio_tag_ids = fields.Many2many("x_repse_tag", relation="x_repse_tag_rel", column1="x_repse_id", column2="x_tag_id", string="Etiquetas")
