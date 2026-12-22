import base64
import csv
import io

from odoo import models

from ..engine.jsonrpc import INVALID_PARAMS, JsonRpcError
from ..engine.schema import DOMAIN_HELP
from ..models.mcp_tool_mixin import mcp_tool

_ABSOLUTE_ROW_CAP = 2000
_DEFAULT_LIMIT = 80
_EXPORT_ROW_CAP = 20000


class McpToolCoreRead(models.AbstractModel):
    _name = "mcp.tool.core.read"
    _description = "MCP Tools: Read"
    _inherit = "mcp.tool.mixin"

    @mcp_tool(
        "search_records", title="Search records", risk="low",
        description="Search a model and return selected fields. Runs as the "
                    "current user; record rules apply. Capped at the policy row "
                    "limit (200 by default).",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "domain", "type": "array", "default": [],
             "description": DOMAIN_HELP},
            {"name": "fields", "type": "array", "items": {"type": "string"},
             "description": "Field names to return; default a compact set."},
            {"name": "limit", "type": "integer", "default": _DEFAULT_LIMIT, "maximum": _ABSOLUTE_ROW_CAP},
            {"name": "offset", "type": "integer", "default": 0},
            {"name": "order", "type": "string"},
        ])
    def search_records(self, model, domain=None, fields=None, limit=None, offset=0, order=None):
        Model = self._pyb_read_model(model)
        limit = min(int(limit or _DEFAULT_LIMIT), _ABSOLUTE_ROW_CAP)
        records = Model.search(domain or [], limit=limit, offset=offset or 0, order=order)
        return {
            "model": model,
            "count": len(records),
            "records": records.read(self._pyb_fields(Model, fields)),
        }

    @mcp_tool(
        "read_records", title="Read records", risk="low",
        description="Read specific fields of records by id.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "ids", "type": "array", "items": {"type": "integer"}, "required": True},
            {"name": "fields", "type": "array", "items": {"type": "string"}},
        ])
    def read_records(self, model, ids, fields=None):
        Model = self._pyb_read_model(model)
        records = Model.browse(ids).exists()
        return {"model": model, "records": records.read(self._pyb_fields(Model, fields))}

    @mcp_tool(
        "search_count", title="Count records", risk="low",
        description="How many records match a domain. Cheap - no row data returned.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "domain", "type": "array", "default": [],
             "description": DOMAIN_HELP},
        ])
    def search_count(self, model, domain=None):
        Model = self._pyb_read_model(model)
        return {"model": model, "count": Model.search_count(domain or [])}

    @mcp_tool(
        "read_group", title="Grouped aggregate", risk="low",
        description="Aggregate a model by one or more group-by expressions - the "
                    "safe way to get totals and breakdowns. Never row-capped "
                    "(it returns aggregates, not rows).",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "domain", "type": "array", "default": [],
             "description": DOMAIN_HELP},
            {"name": "groupby", "type": "array", "items": {"type": "string"}, "required": True},
            {"name": "aggregates", "type": "array", "items": {"type": "string"},
             "description": "e.g. [\"amount_total:sum\", \"__count\"]."},
            {"name": "having", "type": "array"},
            {"name": "limit", "type": "integer"},
            {"name": "order", "type": "string"},
        ])
    def read_group(self, model, groupby, domain=None, aggregates=None, having=None,
                   limit=None, order=None):
        Model = self._pyb_read_model(model)
        aggregates = aggregates or ["__count"]
        rows = Model._read_group(domain or [], groupby=groupby, aggregates=aggregates,
                                 having=having or [], limit=limit, order=order)
        keys = list(groupby) + list(aggregates)
        return {"model": model, "groups": [dict(zip(keys, row)) for row in rows]}

    @mcp_tool(
        "get_messages", title="Get chatter messages", risk="low",
        description="The chatter (mail.message) thread for one record.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "id", "type": "integer", "required": True},
            {"name": "limit", "type": "integer", "default": 30},
        ])
    def get_messages(self, model, id, limit=30):
        Model = self._pyb_read_model(model)
        record = Model.browse(id).exists()
        if not record:
            raise JsonRpcError(INVALID_PARAMS, f"{model}#{id} not found")
        messages = record.message_ids[: int(limit or 30)] if "message_ids" in Model._fields \
            else self.env["mail.message"].browse()
        return {"messages": messages.read(
            ["date", "author_id", "email_from", "subject", "body", "message_type"])}

    @mcp_tool(
        "print_report", title="Print a report", risk="medium", has_side_effects=True,
        crud="side_effect",
        description="Render a QWeb/PDF report for one or more records, store it as "
                    "an ir.attachment, and return an odoo:// resource URI. Writes a "
                    "filestore blob, so it goes straight to the approval path.",
        params=[
            {"name": "report", "type": "string", "required": True,
             "description": "Report action xml id or report_name."},
            {"name": "ids", "type": "array", "items": {"type": "integer"}, "required": True},
        ])
    def print_report(self, report, ids):
        pdf, action = self.env["mcp.resource"]._render_report_pdf(report, ids or [])
        import base64
        attachment = self.env["ir.attachment"].create({
            "name": "%s.pdf" % (action.name or report),
            "type": "binary",
            "datas": base64.b64encode(pdf),
            "mimetype": "application/pdf",
            "res_model": action.model,
            "res_id": (ids or [None])[0],
        })
        return {
            "created": attachment,
            "result": {"uri": "odoo://record/ir.attachment/%s/datas" % attachment.id,
                       "attachment_id": attachment.id, "mimetype": "application/pdf",
                       "bytes": len(pdf)},
        }

    @mcp_tool(
        "export_records", title="Export records", risk="high", has_side_effects=True,
        description="Export records to CSV or XLSX, traversing relations via "
                    "'a/b/c' field paths. The exfiltration path (plan 5.11): off "
                    "unless the caller's policy sets 'Allow export_records', never "
                    "includes a PII / policy-denied column, and - because a file "
                    "that has left the building cannot be un-sent - runs through an "
                    "approved change-set, so it also needs 'Allow irreversible' or "
                    "a human approval.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "domain", "type": "array", "default": [],
             "description": DOMAIN_HELP},
            {"name": "fields", "type": "array", "items": {"type": "string"}, "required": True,
             "description": "Field paths; '/' traverses a relation, e.g. "
                            "'partner_id/country_id/name'."},
            {"name": "format", "type": "string", "enum": ["csv", "xlsx"], "default": "csv"},
        ])
    def export_records(self, model, fields, domain=None, format="csv"):
        Model = self._pyb_read_model(model)
        paths = [p for p in (fields or []) if p]
        if not paths:
            raise JsonRpcError(INVALID_PARAMS, "export_records needs at least one field path.")
        records = Model.search(domain or [], limit=_EXPORT_ROW_CAP)
        rows = records.export_data(paths).get("datas", [])
        fmt = (format or "csv").lower()
        if fmt == "xlsx":
            blob = self._pyb_export_xlsx(paths, rows)
            mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext = "xlsx"
        else:
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(paths)
            writer.writerows(rows)
            blob = buffer.getvalue().encode("utf-8")
            mimetype, ext = "text/csv", "csv"
        attachment = self.env["ir.attachment"].create({
            "name": "%s_export.%s" % (model.replace(".", "_"), ext),
            "type": "binary",
            "datas": base64.b64encode(blob),
            "mimetype": mimetype,
            "res_model": model,
        })
        return {
            "created": attachment,
            "result": {
                "uri": "odoo://record/ir.attachment/%s/datas" % attachment.id,
                "attachment_id": attachment.id, "mimetype": mimetype,
                "fields": paths, "rows": len(rows), "bytes": len(blob),
                "truncated": len(records) >= _EXPORT_ROW_CAP,
            },
        }

    @staticmethod
    def _pyb_export_xlsx(headers, rows):
        try:
            import xlsxwriter
        except ImportError as error:
            raise JsonRpcError(
                INVALID_PARAMS,
                "XLSX export needs the 'xlsxwriter' package (a standard Odoo "
                "dependency); ask for format='csv' instead.") from error
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {"in_memory": True})
        sheet = book.add_worksheet("export")
        bold = book.add_format({"bold": True})
        for col, header in enumerate(headers):
            sheet.write(0, col, header, bold)
        for r, row in enumerate(rows, start=1):
            for c, value in enumerate(row):
                sheet.write(r, c, value)
        book.close()
        return buffer.getvalue()

    @mcp_tool(
        "read_resource", title="Read an odoo:// resource", risk="low",
        description="Materialise a binary or text field, or a rendered report, by "
                    "odoo:// URI - so blobs are fetched on demand, never inlined.",
        params=[{"name": "uri", "type": "string", "required": True}])
    def read_resource(self, uri):
        return self.env["mcp.resource"]._resolve(uri)

    def _pyb_read_model(self, model):
        if model not in self.env:
            raise JsonRpcError(INVALID_PARAMS, f"Unknown model {model!r}")
        Model = self.env[model]
        if not Model.has_access("read"):
            from ..engine.jsonrpc import SERVER_FORBIDDEN
            raise JsonRpcError(SERVER_FORBIDDEN, f"No read access to {model!r}")
        return Model

    @staticmethod
    def _pyb_fields(Model, fields):
        if fields:
            return [f for f in fields if f in Model._fields]
        preferred = [f for f in ("display_name", "name", "state", "create_date", "write_date")
                     if f in Model._fields]
        return preferred or ["display_name"]
