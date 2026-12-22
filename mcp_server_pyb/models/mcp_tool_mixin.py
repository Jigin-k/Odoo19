import functools
import json
import logging
import time

from odoo import SUPERUSER_ID, api, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..engine import provenance
from ..engine import schema as schema_engine
from ..engine.error_sanitizer import scrub as _scrub_error

_PAYLOAD_LOGGING_PARAM = "mcp_server_pyb.payload_logging"

_MAX_METHOD_RETURN = 500

_logger = logging.getLogger(__name__)

SURFACE_MCP = "mcp"
SURFACE_COPILOT = "copilot"
SURFACE_AGENT = "agent"
ALL_SURFACES = (SURFACE_MCP, SURFACE_COPILOT, SURFACE_AGENT)

RISK_LEVELS = ("low", "medium", "high", "critical")

_SURFACE_FLAG = {SURFACE_MCP: "surface_mcp", SURFACE_COPILOT: "surface_copilot",
                 SURFACE_AGENT: "surface_agent"}

_DISCOVERY_CACHE = {}

_SCHEMA_CACHE = {}


def mcp_tool(name, *, title=None, description=None, params=None, scopes=("read",),
             risk="low", surfaces=ALL_SURFACES, has_side_effects=False, writes=False,
             crud=None):
    if risk not in RISK_LEVELS:
        raise ValueError(f"unknown risk {risk!r}")

    def decorator(func):
        func._mcp_tool = {
            "name": name,
            "title": title or name.replace("_", " ").title(),
            "description": description or (func.__doc__ or "").strip(),
            "params": list(params or []),
            "scopes": tuple(scopes),
            "risk": risk,
            "surfaces": tuple(surfaces),
            "has_side_effects": bool(has_side_effects),
            "writes": bool(writes),
            "crud": crud or ("side_effect" if has_side_effects else "write" if writes else "read"),
            "method": func.__name__,
        }

        @functools.wraps(func)
        def wrapper(self, *args, **kwargs):
            return func(self, *args, **kwargs)

        wrapper._mcp_tool = func._mcp_tool
        return wrapper

    return decorator


class McpToolMixin(models.AbstractModel):
    _name = "mcp.tool.mixin"
    _description = "MCP Tool Provider Mixin"

    _mcp_tool_provider = True

    @api.model
    def _discover(self):
        cache_key = id(self.env.registry)
        cached = _DISCOVERY_CACHE.get(cache_key)
        if cached is not None:
            return cached
        found = {}
        for model_name, Model in self.env.registry.models.items():
            if not getattr(Model, "_mcp_tool_provider", False):
                continue
            for attr_name in dir(Model):
                attr = getattr(Model, attr_name, None)
                meta = getattr(attr, "_mcp_tool", None)
                if not meta:
                    continue
                if meta["name"] in found:
                    _logger.warning("Duplicate MCP tool %r on %s and %s",
                                    meta["name"], found[meta["name"]][0], model_name)
                found[meta["name"]] = (model_name, meta["method"], meta)
        _DISCOVERY_CACHE[cache_key] = found
        return found

    @api.model
    def _invalidate_discovery(self):
        _DISCOVERY_CACHE.pop(id(self.env.registry), None)
        _SCHEMA_CACHE.pop(id(self.env.registry), None)

    @api.model
    def _schema_for(self, name, params):
        cache = _SCHEMA_CACHE.setdefault(id(self.env.registry), {})
        if name not in cache:
            cache[name] = schema_engine.build_tool_schema(params)
        return cache[name]

    @staticmethod
    def _db_tool_schema(row):
        empty = {"type": "object", "properties": {}, "additionalProperties": False}
        raw = (row.input_schema or "").strip()
        if not raw:
            return empty
        try:
            parsed = json.loads(raw)
        except ValueError:
            return empty
        return parsed if isinstance(parsed, dict) else empty

    @api.model
    def _tool_meta(self, name):
        entry = self._discover().get(name)
        return entry[2] if entry else None

    @api.model
    def _category_for_model(self, model_name):
        description = getattr(self.env.registry.models[model_name], "_description", "") or ""
        prefix = "MCP Tools: "
        if description.startswith(prefix):
            return description[len(prefix):]
        return description or "General"

    @api.model
    def _list_tools(self, surface=SURFACE_MCP, policy=None, readonly=False):
        by_name = {}
        for name, (_model, _method, meta) in self._discover().items():
            if surface not in meta["surfaces"]:
                continue
            if readonly and (meta["writes"] or meta["has_side_effects"]):
                continue
            by_name[name] = {
                "name": name,
                "title": meta["title"],
                "description": meta["description"],
                "inputSchema": self._schema_for(name, meta["params"]),
                "_meta": {"risk": meta["risk"], "writes": meta["writes"],
                          "hasSideEffects": meta["has_side_effects"],
                          "category": self._category_for_model(_model)},
            }
        for row in self.env["mcp.tool"].sudo().search([
                (_SURFACE_FLAG[surface], "=", True),
                ("company_id", "in", (self.env.company.id, False))]):
            if readonly and (row.writes or row.has_side_effects):
                continue
            by_name[row.name] = {
                "name": row.name,
                "title": row.title or row.name.replace("_", " ").title(),
                "description": row.description or "",
                "inputSchema": self._db_tool_schema(row),
                "_meta": {"risk": row.risk, "writes": row.writes,
                          "hasSideEffects": row.has_side_effects, "source": "db",
                          "category": row.category or "Custom"},
            }
        return [by_name[name] for name in sorted(by_name)]

    @api.model
    def _dispatch(self, name, arguments, *, surface, key=None, agent=None,
                  user=None, thread_taint=None, dry_run=False, readonly=False,
                  ip=None, protocol_revision=None, method="tools/call"):
        from ..engine.jsonrpc import (JsonRpcError, METHOD_NOT_FOUND, INVALID_PARAMS,
                                      SERVER_FORBIDDEN, SERVER_RATE_LIMITED)

        entry = self._discover().get(name)
        if not entry:
            if self.env["mcp.tool"].sudo().search_count([("name", "=", name)]):
                raise JsonRpcError(
                    METHOD_NOT_FOUND,
                    f"{name!r} is a DB-defined tool; server-action execution is not "
                    f"enabled in this build.")
            raise JsonRpcError(METHOD_NOT_FOUND, f"Unknown tool {name!r}")
        model_name, method_name, meta = entry
        if surface not in meta["surfaces"]:
            raise JsonRpcError(SERVER_FORBIDDEN, f"Tool {name!r} is not available on this surface")

        acting_user = user or (key.user_id if key else None) or self.env.user
        is_write = bool(meta["writes"] or meta["has_side_effects"])
        if readonly and is_write:
            raise JsonRpcError(
                SERVER_FORBIDDEN,
                f"Tool {name!r} writes data, but this session is read-only "
                f"(the write scope was not granted). Reconnect and allow writes.")
        log_vals = {
            "key_id": key.id if key else False,
            "agent_ref": agent if isinstance(agent, str) else getattr(agent, "name", False),
            "surface": surface,
            "user_id": acting_user.id,
            "tool_name": name,
            "method": method,
            "protocol_revision": protocol_revision,
            "ip": ip,
        }
        if self._pyb_payload_logging():
            log_vals["arguments"] = dict(arguments) if isinstance(arguments, dict) else arguments

        started = time.monotonic()
        write_result = None
        read_result = None
        try:
            if key:
                allowed, retry_after = key._check_rate_limit()
                if not allowed:
                    raise JsonRpcError(
                        SERVER_RATE_LIMITED, "Rate limit exceeded for this key.",
                        data={"retryAfter": round(retry_after, 1)})
            schema_engine.validate(arguments or {}, schema_engine.build_tool_schema(meta["params"]))

            if is_write:
                write_result = self._pyb_run_write(
                    name, model_name, method_name, meta, arguments or {},
                    surface=surface, key=key, agent=agent, user=acting_user,
                    thread_taint=thread_taint)
            else:
                read_result = self._pyb_run_read(
                    name, model_name, method_name, meta, arguments or {},
                    surface=surface, key=key, agent=agent, user=acting_user,
                    thread_taint=thread_taint, ip=ip,
                    protocol_revision=protocol_revision)
                self._pyb_taint_from_read(
                    name, arguments or {}, read_result,
                    key=key, user=acting_user, thread_taint=thread_taint)
        except Exception as error:
            status, message = self._pyb_classify_error(error)
            self._pyb_log_call(dict(
                log_vals, status=status, error_message=(message or "")[:500],
                duration_ms=int((time.monotonic() - started) * 1000)))
            if isinstance(error, JsonRpcError):
                raise
            if isinstance(error, AccessError):
                raise JsonRpcError(SERVER_FORBIDDEN, _scrub_error(str(error))) from error
            if isinstance(error, (UserError, ValidationError)):
                raise JsonRpcError(INVALID_PARAMS, _scrub_error(str(error))) from error
            raise

        duration_ms = int((time.monotonic() - started) * 1000)
        if is_write:
            log_status = {"applied": "ok", "approval_required": "approval_required",
                          "preview_unavailable": "approval_required",
                          "refused": "denied"}.get(write_result.get("status"), "ok")
            self._pyb_log_call_inline(dict(
                log_vals, status=log_status, changeset_id=write_result.get("changeset_id"),
                error_message=((write_result.get("reason") or "")[:500]
                               if write_result.get("status") == "refused" else False),
                duration_ms=duration_ms,
                result_bytes=self._pyb_result_bytes(write_result)))
            if write_result.get("status") == "refused":
                raise JsonRpcError(
                    SERVER_FORBIDDEN, write_result.get("reason") or "Refused by policy.",
                    data={"changeset_id": write_result.get("changeset_id")})
            return write_result

        self._pyb_log_call(dict(
            log_vals, status="ok", duration_ms=duration_ms,
            result_bytes=self._pyb_result_bytes(read_result),
            result_rows=self._pyb_result_rows(read_result)))
        return read_result

    @api.model
    def _pyb_run_write(self, name, model_name, method_name, meta, arguments, *,
                       surface, key=None, agent=None, user=None, thread_taint=None):
        from ..engine.jsonrpc import JsonRpcError, SERVER_FORBIDDEN
        user = user or self.env.user
        policy = self.env["mcp.policy"]._resolve(key=key, agent=agent, user=user)
        if not policy:
            raise JsonRpcError(
                SERVER_FORBIDDEN,
                "No MCP access policy resolved for this caller; refusing the write.")
        taint = thread_taint or self.env["mcp.thread.taint"]._load(key=key, user=user)

        from .mcp_changeset import TOOL_MODEL
        model_arg = arguments.get("model") or TOOL_MODEL.get(name)
        values = arguments.get("values")
        if isinstance(values, dict):
            fields_touched = list(values)
        elif isinstance(values, list):
            fields_touched = sorted({k for row in values if isinstance(row, dict) for k in row})
        elif isinstance(arguments.get("fields"), list):
            fields_touched = list(arguments["fields"])
        else:
            fields_touched = None

        decision, reason, effective_risk = policy.check_call(
            meta, model=model_arg, fields_touched=fields_touched,
            tainted=bool(taint and taint.tainted), surface=surface)

        callable_ = getattr(self.env[model_name], method_name)
        return self.env["mcp.changeset"].run(
            tool_name=name, meta=meta, surface=surface, callable_=callable_,
            arguments=arguments, decision=decision, reason=reason,
            effective_risk=effective_risk, policy=policy,
            key=key, agent=agent, user=user, taint=taint)

    @api.model
    def _pyb_run_read(self, name, model_name, method_name, meta, arguments, *,
                      surface, key=None, agent=None, user=None, thread_taint=None,
                      ip=None, protocol_revision=None):
        from ..engine.jsonrpc import (JsonRpcError, SERVER_FORBIDDEN,
                                      SERVER_APPROVAL_REQUIRED)
        user = user or self.env.user
        policy = self.env["mcp.policy"]._resolve(key=key, agent=agent, user=user)
        model_arg = arguments.get("model")

        if policy:
            decision, reason, _risk = policy.check_call(
                meta, model=model_arg, fields_touched=arguments.get("fields"),
                surface=surface)
            if decision == "refused":
                raise JsonRpcError(SERVER_FORBIDDEN, reason)
            if decision == "approval_required":
                raise JsonRpcError(SERVER_APPROVAL_REQUIRED, reason)
            arguments = policy._apply_domain_filter(meta, arguments)
            if policy.egress_id:
                blocked, message = policy.egress_id._would_block()
                if blocked:
                    raise JsonRpcError(SERVER_APPROVAL_REQUIRED, message)

        provider = self.env[model_name].with_context(
            mcp_call_key_id=key.id if key else False,
            mcp_call_surface=surface,
            mcp_call_ip=ip,
            mcp_call_revision=protocol_revision)
        result = getattr(provider, method_name)(**arguments)

        if policy:
            result = policy._scrub_result(result, model_arg)
            if policy.egress_id:
                policy.egress_id._account(
                    self._pyb_result_rows(result) or 0,
                    self._pyb_result_bytes(result) or 0)
        return result

    @api.model
    def _pyb_taint_from_read(self, name, arguments, result, *, key=None, user=None,
                             thread_taint=None):
        if not isinstance(result, dict):
            return
        hits = result.pop("_taint", None) or []
        if hits:
            if thread_taint is not None:
                for hit in hits:
                    thread_taint.observe(provenance.UNTRUSTED, source=hit)
            try:
                self.env["mcp.thread.taint"]._mark(key=key, user=user, sources=hits)
            except Exception:
                _logger.exception("MCP taint tagging failed for %r", name)
        if name not in ("search_records", "read_records", "get_messages"):
            return
        rows = result.get("records") or result.get("messages") or []
        if not rows:
            return
        try:
            rules = self.env["mcp.trust.rule"]._rule_map()
            model = ("mail.message" if name == "get_messages"
                     else arguments.get("model"))
            hits = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                from_mail = (name == "get_messages"
                             and str(row.get("message_type") or "") in ("email", "email_outgoing"))
                for field_name, value in row.items():
                    if field_name == "id" or not isinstance(value, str) or not value.strip():
                        continue
                    level = provenance.classify_field(
                        model or "mail.message", field_name, rules=rules,
                        from_incoming_mail=from_mail)
                    if level == provenance.UNTRUSTED:
                        hits.append({"res_model": model or "mail.message",
                                     "res_id": row.get("id"), "field": field_name,
                                     "snippet": value[:200]})
            if not hits:
                return
            if thread_taint is not None:
                for hit in hits:
                    thread_taint.observe(provenance.UNTRUSTED, source=hit)
            self.env["mcp.thread.taint"]._mark(key=key, user=user, sources=hits)
        except Exception:
            _logger.exception("MCP taint tagging failed for %r", name)

    def _pyb_write_vals(self, Model, values):
        if not isinstance(values, dict):
            raise UserError(self.env._("Expected an object of field values."))
        unknown = sorted(k for k in values if k not in Model._fields)
        if unknown:
            raise UserError(self.env._(
                "Unknown field(s) on %(model)s: %(fields)s",
                model=Model._name, fields=", ".join(unknown)))
        return dict(values)

    def _pyb_recreate_vals(self, Model, record):
        skip = {"id", "display_name", "create_date", "create_uid", "write_date", "write_uid"}
        vals = {}
        for fname, field in Model._fields.items():
            if fname in skip or not field.store or field.type == "binary":
                continue
            if field.compute and not getattr(field, "inverse", False):
                continue
            if field.readonly and not getattr(field, "inverse", False):
                continue
            value = record[fname]
            if field.type == "many2one":
                vals[fname] = value.id or False
            elif field.type in ("many2many", "one2many"):
                vals[fname] = list(value.ids)
            else:
                vals[fname] = value
        return vals

    @staticmethod
    def _pyb_jsonify(value):
        cap = _MAX_METHOD_RETURN
        if isinstance(value, models.BaseModel):
            ids = value.ids
            if len(ids) > cap:
                return ids[:cap] + ["... [%d of %d ids]" % (cap, len(ids))]
            return ids
        if isinstance(value, (list, tuple)) and len(value) > cap:
            value = list(value[:cap]) + ["... [%d of %d items]" % (cap, len(value))]
        try:
            json.dumps(value, default=str)
            return value
        except (TypeError, ValueError):
            return str(value)[:20000]

    @api.model
    def _pyb_log_call(self, vals):
        try:
            with self.env.registry.cursor() as cr:
                cr.execute("SET LOCAL lock_timeout = '3s'")
                cr.execute("SET LOCAL statement_timeout = '10s'")
                api.Environment(cr, SUPERUSER_ID, {})["mcp.log"]._record(**vals)
                cr.commit()
        except Exception:
            _logger.exception("mcp.log: could not record call to %r", vals.get("tool_name"))

    @api.model
    def _pyb_log_call_inline(self, vals):
        try:
            self.env.flush_all()
        except Exception:
            _logger.exception("mcp.log: flush before inline log failed")
        try:
            with self.env.cr.savepoint():
                self.env["mcp.log"].sudo()._record(**vals)
        except Exception:
            _logger.exception("mcp.log: could not record call to %r", vals.get("tool_name"))

    @api.model
    def _pyb_payload_logging(self):
        return self.env["ir.config_parameter"].sudo().get_param(
            _PAYLOAD_LOGGING_PARAM) in ("True", "true", "1")

    @staticmethod
    def _pyb_classify_error(error):
        from ..engine import jsonrpc
        if isinstance(error, jsonrpc.JsonRpcError):
            return {
                jsonrpc.SERVER_RATE_LIMITED: "rate_limited",
                jsonrpc.SERVER_APPROVAL_REQUIRED: "approval_required",
                jsonrpc.SERVER_FORBIDDEN: "denied",
                jsonrpc.SERVER_UNAUTHENTICATED: "denied",
            }.get(error.code, "error"), error.message
        return "error", str(error)

    @staticmethod
    def _pyb_result_bytes(result):
        try:
            return len(json.dumps(result, default=str))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _pyb_result_rows(result):
        rows = None
        if isinstance(result, dict):
            rows = 0
            for value in result.values():
                if isinstance(value, list):
                    rows = len(value)
                    break
        elif isinstance(result, list):
            rows = len(result)
        return max(rows or 0, 1)
