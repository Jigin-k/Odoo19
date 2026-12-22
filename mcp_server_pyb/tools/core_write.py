from odoo import models
from odoo.exceptions import UserError

from ..models.mcp_tool_mixin import mcp_tool

_BLOCKED_METHODS = {
    "create", "write", "unlink", "browse", "search", "search_read", "read",
    "read_group", "_read_group", "load", "export_data", "check_access",
    "sudo", "with_user", "with_env", "with_context", "with_company",
    "fields_get", "default_get", "flush_recordset", "invalidate_recordset",
    "name_create", "copy", "copy_data",
    "read_progress_bar", "search_panel_select_range",
    "search_panel_select_multi_range", "formatted_read_group",
    "run", "method_direct_trigger",
}

_BLOCKED_METHOD_MODELS = ("ir.actions", "ir.cron")


class McpToolCoreWrite(models.AbstractModel):
    _name = "mcp.tool.core.write"
    _description = "MCP Tools: Write"
    _inherit = "mcp.tool.mixin"

    @mcp_tool(
        "create_records", title="Create records", scopes=("read_write",),
        risk="medium", writes=True, crud="create",
        description="Create one or more records. Previewed as a diff before commit.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "values", "type": "array", "items": {"type": "object"}, "required": True},
        ])
    def create_records(self, model, values):
        if model not in self.env:
            raise UserError(self.env._("Unknown model %r", model))
        Model = self.env[model]
        Model.check_access("create")
        records = Model.create([self._pyb_write_vals(Model, row) for row in (values or [])])
        return {
            "created": records,
            "result": {"model": model, "created_ids": records.ids,
                       "display_names": records.mapped("display_name")},
        }

    @mcp_tool(
        "update_records", title="Update records", scopes=("read_write",),
        risk="medium", writes=True, crud="write",
        description="Write field values to existing records. Effective risk is "
                    "resolved per call from the model and fields touched, not this "
                    "floor (plan 5.6).",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "ids", "type": "array", "items": {"type": "integer"}, "required": True},
            {"name": "values", "type": "object", "required": True},
        ])
    def update_records(self, model, ids, values):
        if model not in self.env:
            raise UserError(self.env._("Unknown model %r", model))
        Model = self.env[model]
        records = Model.browse(ids or []).exists()
        if not records:
            raise UserError(self.env._("No %(model)s record found for %(ids)s",
                                       model=model, ids=ids))
        records.check_access("write")
        records.write(self._pyb_write_vals(Model, values))
        return {"written": records,
                "result": {"model": model, "updated_ids": records.ids}}

    @mcp_tool(
        "delete_records", title="Delete records", scopes=("read_write",),
        risk="high", writes=True, crud="unlink",
        description="Unlink records. Reversible by re-creating from the stored "
                    "payload where the reversibility table allows.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "ids", "type": "array", "items": {"type": "integer"}, "required": True},
        ])
    def delete_records(self, model, ids):
        if model not in self.env:
            raise UserError(self.env._("Unknown model %r", model))
        Model = self.env[model]
        records = Model.browse(ids or []).exists()
        if not records:
            raise UserError(self.env._("No %(model)s record found for %(ids)s",
                                       model=model, ids=ids))
        records.check_access("unlink")
        deleted = [{"model": model, "id": record.id,
                    "values": self._pyb_recreate_vals(Model, record),
                    "display": record.display_name} for record in records]
        records.unlink()
        return {"deleted": deleted,
                "result": {"model": model, "deleted_ids": [d["id"] for d in deleted]}}

    @mcp_tool(
        "post_message", title="Post a chatter message", scopes=("read_write",),
        risk="medium", has_side_effects=True, crud="side_effect",
        description="Post a note or comment to a record's chatter. Cannot be "
                    "previewed (mail leaves the transaction) - goes straight to "
                    "the approval path.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "id", "type": "integer", "required": True},
            {"name": "body", "type": "string", "required": True},
            {"name": "subtype", "type": "string", "default": "mail.mt_note"},
        ])
    def post_message(self, model, id, body, subtype="mail.mt_note"):
        if model not in self.env:
            raise UserError(self.env._("Unknown model %r", model))
        record = self.env[model].browse(id).exists()
        if not record:
            raise UserError(self.env._("%(model)s#%(id)s not found", model=model, id=id))
        if not hasattr(record, "message_post"):
            raise UserError(self.env._("%s has no chatter.", model))
        record.check_access("write")
        message = record.message_post(body=body, subtype_xmlid=subtype or "mail.mt_note")
        return {"written": record,
                "result": {"message_id": message.id, "model": model, "res_id": id}}

    @mcp_tool(
        "call_method", title="Call a model method", scopes=("read_write",),
        risk="high", writes=True, crud="call",
        description="Invoke a public method on a recordset. Private ('_'-prefixed) "
                    "methods are always blocked. Prefer a business-workflow tool "
                    "when one exists.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "method", "type": "string", "required": True},
            {"name": "ids", "type": "array", "items": {"type": "integer"}, "default": []},
            {"name": "kwargs", "type": "object", "default": {}},
        ])
    def call_method(self, model, method, ids=None, kwargs=None):
        if model not in self.env:
            raise UserError(self.env._("Unknown model %r", model))
        if any(model == m or model.startswith(m + ".") for m in _BLOCKED_METHOD_MODELS):
            raise UserError(self.env._(
                "Methods on %r cannot be called through MCP (they run with elevated "
                "privilege). Use a business-workflow tool instead.", model))
        if (method.startswith("_") or method.startswith("web_")
                or method in _BLOCKED_METHODS or hasattr(models.BaseModel, method)):
            raise UserError(self.env._(
                "Method %r cannot be called through MCP - private, generic-ORM and "
                "web data-access methods are blocked. Use a CRUD or workflow tool.", method))
        Model = self.env[model]
        records = Model.browse(ids or [])
        if ids:
            records = records.exists()
            records.check_access("write")
        func = getattr(records, method, None)
        if not callable(func):
            raise UserError(self.env._("%(model)s has no public method %(method)r",
                                       model=model, method=method))
        returned = func(**(kwargs or {}))
        return {"written": records,
                "result": {"model": model, "method": method, "ids": records.ids,
                           "return": self._pyb_jsonify(returned)}}
