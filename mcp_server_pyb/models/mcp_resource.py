import base64
import mimetypes

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..engine.jsonrpc import INVALID_PARAMS, JsonRpcError

_SCHEME = "odoo://"


class McpResource(models.Model):
    _name = "mcp.resource"
    _description = "MCP Pinned Resource"
    _order = "name"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company,
        help="Leave empty to list this pinned resource for every company.")
    uri = fields.Char(required=True, help="An odoo:// URI, resolved on resources/read.")
    description = fields.Text()
    mime_type = fields.Char()
    active = fields.Boolean(default=True)

    _uri_uniq = models.Constraint(
        "UNIQUE (uri)", "This URI is already pinned.")

    @api.model
    def _resolve(self, uri):
        if not uri or not uri.startswith(_SCHEME):
            raise JsonRpcError(INVALID_PARAMS, f"Not an odoo:// URI: {uri!r}")
        kind, _slash, tail = uri[len(_SCHEME):].partition("/")
        if kind == "record":
            return self._resolve_record(tail)
        if kind == "report":
            return self._resolve_report(tail)
        if kind == "search":
            raise JsonRpcError(INVALID_PARAMS, "odoo://search/* resources land in Phase 4.")
        raise JsonRpcError(INVALID_PARAMS, f"Unknown odoo:// resource kind {kind!r}")

    @api.model
    def _resolve_record(self, tail):
        parts = (tail or "").split("/")
        if len(parts) != 3 or not all(parts):
            raise JsonRpcError(INVALID_PARAMS,
                               "Expected odoo://record/<model>/<id>/<field>")
        model_name, raw_id, field_name = parts
        if model_name not in self.env:
            raise JsonRpcError(INVALID_PARAMS, f"Unknown model {model_name!r}")
        try:
            rec_id = int(raw_id)
        except ValueError:
            raise JsonRpcError(INVALID_PARAMS, f"Bad record id {raw_id!r}") from None

        Model = self.env[model_name]
        field = Model._fields.get(field_name)
        if field is None:
            raise JsonRpcError(INVALID_PARAMS, f"{model_name} has no field {field_name!r}")
        record = Model.browse(rec_id).exists()
        if not record:
            raise JsonRpcError(INVALID_PARAMS, f"{model_name}#{rec_id} not found")
        try:
            record.read([field_name])
        except (AccessError, UserError) as error:
            raise JsonRpcError(INVALID_PARAMS, str(error)) from error

        uri = f"{_SCHEME}record/{model_name}/{rec_id}/{field_name}"
        value = record[field_name]
        if field.type == "binary":
            if not value:
                return {"uri": uri, "mimeType": "application/octet-stream", "blob": ""}
            blob = value.decode() if isinstance(value, bytes) else value
            return {"uri": uri, "mimeType": self._guess_mime(record, field_name),
                    "blob": blob}
        if field.type in ("char", "text", "html"):
            mime = "text/html" if field.type == "html" else "text/plain"
            return {"uri": uri, "mimeType": mime, "text": value or ""}
        return {"uri": uri, "mimeType": "text/plain",
                "text": "" if value in (False, None) else str(value)}

    @api.model
    def _resolve_report(self, tail):
        parts = (tail or "").split("/")
        if len(parts) != 2 or not all(parts):
            raise JsonRpcError(INVALID_PARAMS, "Expected odoo://report/<report>/<id>")
        report_ref, raw_id = parts
        try:
            rec_id = int(raw_id)
        except ValueError:
            raise JsonRpcError(INVALID_PARAMS, f"Bad record id {raw_id!r}") from None
        pdf, _action = self._render_report_pdf(report_ref, [rec_id])
        return {"uri": f"{_SCHEME}report/{report_ref}/{rec_id}",
                "mimeType": "application/pdf",
                "blob": base64.b64encode(pdf).decode()}

    @api.model
    def _render_report_pdf(self, report_ref, res_ids):
        action = self.env.ref(report_ref, raise_if_not_found=False)
        if not action or action._name != "ir.actions.report":
            action = self.env["ir.actions.report"].sudo().search(
                [("report_name", "=", report_ref)], limit=1)
        if not action:
            raise JsonRpcError(INVALID_PARAMS, f"Unknown report {report_ref!r}")
        if not res_ids:
            raise JsonRpcError(INVALID_PARAMS, "A report needs at least one record id")
        records = self.env[action.model].browse(res_ids).exists()
        if not records:
            raise JsonRpcError(INVALID_PARAMS, f"No {action.model} record for {res_ids}")
        try:
            records.check_access("read")
        except (AccessError, UserError) as error:
            raise JsonRpcError(INVALID_PARAMS, str(error)) from error
        pdf, _type = self.env["ir.actions.report"].with_context(
            report_pdf_no_attachment=True)._render_qweb_pdf(action.report_name, records.ids)
        return pdf, action

    @staticmethod
    def _guess_mime(record, field_name):
        for candidate in (f"{field_name}_filename", "datas_fname"):
            if candidate in record._fields and record[candidate]:
                guess = mimetypes.guess_type(record[candidate])[0]
                if guess:
                    return guess
        return "application/octet-stream"

    @api.model
    def _list(self):
        return [{
            "uri": r.uri, "name": r.name,
            "description": r.description or "", "mimeType": r.mime_type or "",
        } for r in self.search([])]

    @api.model
    def _templates(self):
        return [
            {"uriTemplate": "odoo://record/{model}/{id}/{field}",
             "name": "Record field", "description": "One binary or text field of one record"},
            {"uriTemplate": "odoo://report/{report}/{id}",
             "name": "Rendered report", "description": "A QWeb/PDF report for one record"},
        ]
