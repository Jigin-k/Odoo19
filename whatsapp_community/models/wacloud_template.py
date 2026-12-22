# -*- coding: utf-8 -*-
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

PLACEHOLDER_RE = re.compile(r"\{\{\s*(\d+)\s*\}\}")


class WaCloudTemplate(models.Model):
    _name = "wacloud.template"
    _description = "WhatsApp Template"
    _order = "name"

    name = fields.Char(required=True)
    template_name = fields.Char("Meta Name", required=True,
                                 help="snake_case name registered with Meta, e.g. order_ready")
    account_id = fields.Many2one("wacloud.account", required=True)
    company_id = fields.Many2one(related="account_id.company_id", store=True)
    lang_code = fields.Char("Language", default="en_US", required=True)
    category = fields.Selection([
        ("marketing", "Marketing"),
        ("utility", "Utility"),
        ("authentication", "Authentication"),
    ], default="utility", required=True)
    model_id = fields.Many2one("ir.model", string="Applies to Model", ondelete="cascade")
    model_name = fields.Char(related="model_id.model", store=True)
    report_id = fields.Many2one("ir.actions.report", string="Attach Report")

    header_type = fields.Selection([
        ("none", "None"), ("text", "Text"), ("image", "Image"),
        ("document", "Document"), ("video", "Video"),
    ], default="none")
    header_text = fields.Char()
    body_text = fields.Text(required=True, help="Use {{1}}, {{2}}, ... for variables")
    footer_text = fields.Char()
    button_ids = fields.One2many("wacloud.template.button", "template_id")
    variable_ids = fields.One2many("wacloud.template.variable", "template_id")

    meta_status = fields.Selection([
        ("draft", "Draft"), ("pending", "Pending"),
        ("approved", "Approved"), ("rejected", "Rejected"),
    ], default="draft", readonly=True, copy=False)
    meta_template_id = fields.Char(readonly=True, copy=False)
    rejection_reason = fields.Char(readonly=True, copy=False)
    active = fields.Boolean(default=True)

    _uniq_account_meta_name_lang = models.Constraint(
        "unique(account_id, template_name, lang_code)",
        "A template with this Meta Name and language already exists for this account.",
    )

    def submit_to_meta(self):
        for tpl in self:
            tpl._check_variable_examples()
            payload = tpl._build_meta_payload()
            res = tpl.account_id._get_client().create_template(tpl.account_id.waba_id, payload)
            tpl.meta_template_id = res.get("id")
            tpl.meta_status = (res.get("status") or "pending").lower()

    def _check_variable_examples(self):
        """Meta rejects a template with {{n}} placeholders in the header or
        body unless every placeholder has a matching example value — surface
        that here as a clear error instead of Meta's generic "Invalid
        parameter" after a round-trip to the API."""
        self.ensure_one()
        missing = []
        texts = [("body", self.body_text)]
        if self.header_type == "text":
            texts.append(("header", self.header_text))
        for component, text in texts:
            indexes = {int(m) for m in PLACEHOLDER_RE.findall(text or "")}
            have = {
                v.index for v in self.variable_ids
                if v.component == component and (v.demo_value or v.static_value)
            }
            for idx in sorted(indexes - have):
                missing.append(self.env._("%(component)s {{%(index)s}}",
                                          component=component.capitalize(), index=idx))
        if missing:
            raise UserError(self.env._(
                "Add a Demo Value for these placeholders in the Variables tab "
                "before submitting — Meta requires an example for every "
                "{{n}} in the template: %s", ", ".join(missing)))

    def sync_status(self):
        for tpl in self:
            res = tpl.account_id._get_client().get_templates(tpl.account_id.waba_id, tpl.template_name)
            data = (res.get("data") or [{}])[0]
            if data:
                tpl.meta_status = (data.get("status") or "pending").lower()
                tpl.rejection_reason = data.get("rejected_reason")

    @api.model
    def _handle_status_update(self, value):
        tpl = self.search([("template_name", "=", value.get("message_template_name"))], limit=1)
        if tpl:
            event = (value.get("event") or "").lower()
            tpl.meta_status = event if event in ("approved", "rejected", "pending") else tpl.meta_status
            tpl.rejection_reason = value.get("reason")

    # -- payload assembly --------------------------------------------------
    def _build_meta_payload(self):
        """Assemble Meta's 'components' array from header/body/footer/buttons,
        with example values pulled from the demo_value of each variable."""
        self.ensure_one()
        components = []

        if self.header_type != "none":
            header = {"type": "HEADER", "format": self.header_type.upper()}
            if self.header_type == "text":
                header["text"] = self.header_text or ""
                examples = self._demo_values("header")
                if examples:
                    header["example"] = {"header_text": examples}
            else:
                header["example"] = {"header_handle": ["<MEDIA_HANDLE>"]}
            components.append(header)

        body = {"type": "BODY", "text": self.body_text or ""}
        body_examples = self._demo_values("body")
        if body_examples:
            body["example"] = {"body_text": [body_examples]}
        components.append(body)

        if self.footer_text:
            components.append({"type": "FOOTER", "text": self.footer_text})

        if self.button_ids:
            buttons = []
            for btn in self.button_ids:
                b = {"type": btn.button_type.upper(), "text": btn.text}
                if btn.button_type == "url" and btn.url:
                    b["url"] = btn.url
                if btn.button_type == "phone_number" and btn.phone_number:
                    b["phone_number"] = btn.phone_number
                buttons.append(b)
            components.append({"type": "BUTTONS", "buttons": buttons})

        return {
            "name": self.template_name,
            "language": self.lang_code,
            "category": self.category.upper(),
            "components": components,
        }

    def _demo_values(self, component):
        self.ensure_one()
        vars_ = self.variable_ids.filtered(lambda v: v.component == component).sorted("index")
        return [v.demo_value or "" for v in vars_]

    # -- send-time rendering -------------------------------------------------
    def _render_components(self, record):
        """Resolve {{n}} from variable_ids (field paths or static values)
        against `record`. Returns the Cloud API 'components' array for
        send_template()."""
        self.ensure_one()
        components = []

        header_params = self._render_params("header", record)
        if header_params:
            components.append({"type": "header", "parameters": header_params})

        body_params = self._render_params("body", record)
        if body_params:
            components.append({"type": "body", "parameters": body_params})

        for btn in self.button_ids.filtered(lambda b: b.button_type == "url"):
            params = self.variable_ids.filtered(
                lambda v: v.component == "button" and v.index == btn.sequence)
            if params:
                value = self._resolve_variable(params[0], record)
                components.append({
                    "type": "button", "sub_type": "url", "index": str(btn.sequence - 1),
                    "parameters": [{"type": "text", "text": value}],
                })

        return components

    def _render_params(self, component, record):
        self.ensure_one()
        vars_ = self.variable_ids.filtered(lambda v: v.component == component).sorted("index")
        return [{"type": "text", "text": self._resolve_variable(v, record)} for v in vars_]

    def _resolve_variable(self, variable, record):
        if variable.source == "static" or not record:
            return variable.static_value or ""
        value = record
        for part in (variable.field_path or "").split("."):
            if not part:
                break
            value = getattr(value, part, None)
            # Stop traversal only on a genuine missing attribute (None),
            # NOT on falsy-but-valid values like 0.0, False, or empty string.
            if value is None:
                value = ""
                break
            # Unwrap a Many2one recordset that is empty (no record linked)
            if hasattr(value, '_name') and not value:
                value = ""
                break
        result = str(value) if value is not None and value != "" else ""
        return result if result else (variable.static_value or "")
