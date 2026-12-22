from odoo import models

from ..models.mcp_tool_mixin import mcp_tool

_MODEL_PAGE = 400


class McpToolCoreDiscovery(models.AbstractModel):
    _name = "mcp.tool.core.discovery"
    _description = "MCP Tools: Discovery"
    _inherit = "mcp.tool.mixin"

    @mcp_tool(
        "list_models", title="List models", risk="low",
        description="List the Odoo models the current user can access, optionally "
                    "filtered by a name fragment.",
        params=[
            {"name": "name_contains", "type": "string",
             "description": "Case-insensitive fragment matched against model name and label."},
            {"name": "transient", "type": "boolean", "default": False,
             "description": "Include transient (wizard) models."},
        ])
    def list_models(self, name_contains=None, transient=False):
        domain = []
        if not transient:
            domain.append(("transient", "=", False))
        if name_contains:
            domain += ["|", ("model", "ilike", name_contains), ("name", "ilike", name_contains)]
        records = self.env["ir.model"].search(domain, limit=_MODEL_PAGE, order="model")
        out = []
        for model in records:
            if model.model not in self.env:
                continue
            if self.env[model.model].has_access("read"):
                out.append({"model": model.model, "name": model.name,
                            "modules": model.modules or ""})
        return {"models": out, "truncated": len(records) == _MODEL_PAGE}

    @mcp_tool(
        "describe_model", title="Describe model", risk="low",
        description="Field metadata for one model - name, type, label, relation, "
                    "required, readonly, selection options - as the current user sees it.",
        params=[
            {"name": "model", "type": "string", "required": True},
            {"name": "attributes", "type": "array", "items": {"type": "string"},
             "description": "Subset of field attributes to return; default a sensible set."},
        ])
    def describe_model(self, model, attributes=None):
        Model = self._pyb_model(model)
        attributes = attributes or ["string", "type", "relation", "required",
                                    "readonly", "help", "selection", "store"]
        fields_meta = Model.fields_get(allfields=None, attributes=attributes)
        return {
            "model": model,
            "description": getattr(Model, "_description", model),
            "fields": fields_meta,
            "access": self._pyb_access(model),
        }

    @mcp_tool(
        "list_modules", title="List installed modules", risk="low",
        description="Installed apps and modules, with version and summary.",
        params=[{"name": "installed_only", "type": "boolean", "default": True}])
    def list_modules(self, installed_only=True):
        domain = [("state", "=", "installed")] if installed_only else []
        mods = self.env["ir.module.module"].sudo().search(domain, order="name")
        return {"modules": [{
            "name": m.name, "shortdesc": m.shortdesc, "installed_version": m.installed_version,
            "state": m.state, "application": m.application,
        } for m in mods]}

    @mcp_tool(
        "whoami", title="Who am I", risk="low",
        description="The acting user, their company, language, timezone and group "
                    "membership - so the model knows whose permissions it is operating under.")
    def whoami(self):
        user = self.env.user
        return {
            "uid": user.id,
            "login": user.login,
            "name": user.name,
            "email": user.email or "",
            "company": {"id": user.company_id.id, "name": user.company_id.name},
            "allowed_companies": user.company_ids.mapped("name"),
            "lang": user.lang,
            "tz": user.tz or "UTC",
            "groups": user.all_group_ids.mapped("full_name"),
            "is_admin": user._is_admin(),
        }

    @mcp_tool(
        "get_access_rights", title="Get access rights", risk="low",
        description="Whether the current user can read / create / write / unlink a "
                    "given model, and the record rules that apply.",
        params=[{"name": "model", "type": "string", "required": True}])
    def get_access_rights(self, model):
        return self._pyb_access(model)

    def _pyb_model(self, model):
        if model not in self.env:
            from ..engine.jsonrpc import INVALID_PARAMS, JsonRpcError
            raise JsonRpcError(INVALID_PARAMS, f"Unknown model {model!r}")
        return self.env[model]

    def _pyb_access(self, model):
        Model = self._pyb_model(model)
        rights = {op: Model.has_access(op) for op in ("read", "create", "write", "unlink")}
        try:
            read_domain = self.env["ir.rule"]._compute_domain(model, "read")
        except Exception:
            read_domain = None
        return {
            "model": model,
            "can": rights,
            "record_rule_domain": str(read_domain) if read_domain else "",
        }
