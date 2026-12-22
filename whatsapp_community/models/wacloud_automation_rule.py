# -*- coding: utf-8 -*-
import logging
import re

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class WaCloudAutomationRule(models.Model):
    _name = "wacloud.automation.rule"
    _description = "WhatsApp Automated Trigger Rule"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    account_id = fields.Many2one(
        "wacloud.account", required=True,
        help="WhatsApp Cloud API Account used to send automated messages.",
    )
    trigger_type = fields.Selection([
        ("sale_order_confirm", "Sale Order Confirmation"),
        ("invoice_post",        "Invoice Generated / Posted"),
        ("delivery_done",       "Delivery Order Validated"),
        ("purchase_confirm",    "Purchase Order Confirmation"),
    ], string="Trigger Event", required=True, index=True)

    mode = fields.Selection([
        ("freeform", "Free-form Message"),
        ("template", "Approved Template"),
    ], default="freeform", required=True)

    body = fields.Text(
        string="Message Body",
        help="Use {{object.name}}, {{object.partner_id.name}}, {{object.amount_total}}, etc. to dynamically insert record values."
    )
    template_id = fields.Many2one(
        "wacloud.template",
        domain="[('meta_status', '=', 'approved')]",
        help="Approved WhatsApp template to send."
    )
    attach_document = fields.Boolean(
        string="Attach PDF Document", default=True,
        help="If checked, automatically renders and attaches the corresponding PDF report (Quotation, Invoice, Delivery Slip, or Purchase Order)."
    )

    # ── Placeholder Renderer ──────────────────────────────────────────────────
    def _render_body(self, record):
        """Replace {{object.attr.path}} placeholders in body text dynamically."""
        self.ensure_one()
        if not self.body:
            return ""

        def _get_val(match):
            expr = match.group(1).strip()  # e.g. "object.partner_id.name"
            parts = expr.split(".")
            if parts[0] == "object":
                obj = record
                for p in parts[1:]:
                    if obj and hasattr(obj, p):
                        obj = getattr(obj, p)
                    else:
                        return ""
                return str(obj) if obj is not False and obj is not None else ""
            return match.group(0)

        return re.sub(r"\{\{\s*(object\.[a-zA-Z0-9_.]+)\s*\}\}", _get_val, self.body)

    # ── PDF Generator ─────────────────────────────────────────────────────────
    def _get_pdf_attachment(self, record):
        """Render standard Odoo Qweb PDF report for the given record."""
        report_xml_ids = {
            "sale.order":     ["sale.action_report_saleorder", "sale.report_saleorder"],
            "account.move":   ["account.account_invoices", "account.account_invoices_without_payment"],
            "stock.picking":  ["stock.action_report_delivery"],
            "purchase.order": ["purchase.action_report_purchase_order"],
        }
        xml_ids = report_xml_ids.get(record._name, [])
        if not xml_ids:
            return None

        report_service = self.env["ir.actions.report"].sudo()
        pdf_content = None

        for xml_id in xml_ids:
            try:
                report = self.env.ref(xml_id, raise_if_not_found=False)
                if report:
                    res = report_service._render_qweb_pdf(xml_id, res_ids=[record.id])
                    if res and res[0]:
                        pdf_content = res[0]
                        break
            except Exception as e:
                _logger.warning("WhatsApp automation: failed rendering PDF %s for %s: %s", xml_id, record.display_name, e)

        if not pdf_content:
            return None

        clean_name = re.sub(r"[^\w\.-]", "_", record.name or "document")
        filename = f"{clean_name}.pdf"
        return self.env["ir.attachment"].sudo().create({
            "name": filename,
            "raw": pdf_content,
            "res_model": record._name,
            "res_id": record.id,
            "mimetype": "application/pdf",
        })



    # ── Dispatcher ────────────────────────────────────────────────────────────
    @api.model
    def _trigger_automated_message(self, trigger_type, record, partner):
        """Main dispatcher called by model action overrides."""
        if not partner:
            return
        phone = (partner.phone or partner.mobile or "").strip()
        if not phone:
            _logger.info("WhatsApp automation [%s]: skipped %s - partner %s has no phone number",
                         trigger_type, record.display_name, partner.name)
            return

        clean_phone = "".join(c for c in phone if c.isdigit())
        if not clean_phone:
            return

        rules = self.search([
            ("trigger_type", "=", trigger_type),
            ("active", "=", True),
        ])

        WaMsg = self.env["wacloud.message"].sudo()

        for rule in rules:
            try:
                body_text = rule._render_body(record) if rule.mode == "freeform" else None
                template  = rule.template_id if rule.mode == "template" else None
                atts      = None

                if rule.attach_document:
                    pdf_att = rule._get_pdf_attachment(record)
                    if pdf_att:
                        atts = pdf_att

                WaMsg._send_outbound(
                    rule.account_id,
                    partner,
                    clean_phone,
                    body=body_text,
                    template=template,
                    record=record,
                    attachments=atts,
                    post_to_channel=True,
                )
                _logger.info("WhatsApp automation [%s]: message sent for %s to %s",
                             trigger_type, record.display_name, clean_phone)
            except Exception as exc:
                _logger.exception("WhatsApp automation [%s]: error processing rule id=%s for %s: %s",
                                 trigger_type, rule.id, record.display_name, exc)
