# -*- coding: utf-8 -*-
from odoo import api, fields, models


class WaCloudReminderRule(models.Model):
    _name = "wacloud.reminder.rule"
    _description = "WhatsApp Payment Reminder Rule"
    _order = "days_overdue"

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda s: s.env.company)
    days_overdue = fields.Integer(required=True)
    template_id = fields.Many2one("wacloud.template", required=True,
                                   domain="[('category', '=', 'utility')]")
    account_id = fields.Many2one("wacloud.account", required=True)
    min_amount = fields.Float(default=0.0)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.model
    def _cron_send_reminders(self):
        if "account.move" not in self.env:
            return
        Move = self.env["account.move"]
        Log = self.env["wacloud.reminder.log"]
        today = fields.Date.today()
        for rule in self.search([("active", "=", True)]):
            cutoff = fields.Date.subtract(today, days=rule.days_overdue)
            invoices = Move.search([
                ("company_id", "=", rule.company_id.id),
                ("move_type", "=", "out_invoice"), ("state", "=", "posted"),
                ("payment_state", "in", ("not_paid", "partial")),
                ("invoice_date_due", "<=", cutoff),
                ("amount_residual", ">=", rule.min_amount),
            ])
            for inv in invoices:
                if Log.search_count([("rule_id", "=", rule.id), ("res_id", "=", inv.id)]):
                    continue
                partner = inv.partner_id
                number = partner.phone
                if not number:
                    continue
                msg = self.env["wacloud.message"]._send_outbound(
                    rule.account_id, partner, number.replace("+", "").replace(" ", ""),
                    template=rule.template_id, record=inv)
                Log.create({
                    "company_id": rule.company_id.id, "rule_id": rule.id,
                    "res_id": inv.id, "partner_id": partner.id, "message_id": msg.id,
                })
