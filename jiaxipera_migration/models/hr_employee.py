# -*- coding: utf-8 -*-
from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    x_studio_cuentas_analiticas = fields.Many2many("account.analytic.account", relation="x_account_analytic_account_hr_employee_rel", column1="hr_employee_id", column2="account_analytic_account_id", string="Cuentas analiticas")
