import logging
import secrets

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..engine.error_sanitizer import scrub as _scrub_error

_logger = logging.getLogger(__name__)

STATES = [
    ("queued", "Queued"),
    ("running", "Running"),
    ("done", "Done"),
    ("error", "Error"),
    ("cancelled", "Cancelled"),
]
FINISHED = ("done", "error", "cancelled")

_DRAIN_BATCH = 5

_NOT_SUBMITTABLE = frozenset({
    "submit_job", "get_job_status", "get_job_result", "cancel_job",
})


class McpTask(models.Model):
    _name = "mcp.task"
    _description = "MCP Deferred Task"
    _order = "create_date desc"
    _rec_name = "handle"

    handle = fields.Char(required=True, index=True, copy=False, readonly=True)
    company_id = fields.Many2one(
        "res.company", index=True, readonly=True, default=lambda self: self.env.company)
    tool_name = fields.Char(required=True, index=True, readonly=True)
    arguments = fields.Json(readonly=True)
    state = fields.Selection(STATES, default="queued", required=True, index=True, readonly=True)
    progress = fields.Float(default=0.0, readonly=True, help="0-100.")

    result = fields.Json(readonly=True)
    error_message = fields.Char(readonly=True)
    changeset_id = fields.Many2one("mcp.changeset", ondelete="set null", readonly=True)

    user_id = fields.Many2one(
        "res.users", required=True, index=True, ondelete="cascade", readonly=True,
        default=lambda self: self.env.user)
    key_id = fields.Many2one("mcp.key", ondelete="cascade", index=True, readonly=True)
    surface = fields.Selection(
        [("mcp", "MCP client"), ("copilot", "Copilot"), ("agent", "Scheduled agent")],
        default="mcp", required=True, readonly=True)
    agent_ref = fields.Char(readonly=True)
    protocol_revision = fields.Char(readonly=True)
    ip = fields.Char(readonly=True)

    started_at = fields.Datetime(readonly=True)
    finished_at = fields.Datetime(readonly=True)
    duration_ms = fields.Integer(readonly=True)
    cancel_requested = fields.Boolean(readonly=True)

    _handle_uniq = models.Constraint(
        "UNIQUE (handle)", "A task handle must be unique.")

    @api.model
    def _submit(self, tool_name, arguments, *, surface="mcp", key=None, agent=None,
                user=None, protocol_revision=None, ip=None):
        user = user or (key.user_id if key else None) or self.env.user
        self._pyb_precheck(tool_name, surface=surface, key=key)
        return self.sudo().create({
            "handle": secrets.token_urlsafe(24),
            "tool_name": tool_name,
            "arguments": arguments or {},
            "surface": surface,
            "key_id": key.id if key else False,
            "agent_ref": agent if isinstance(agent, str) else getattr(agent, "name", False),
            "user_id": user.id,
            "protocol_revision": protocol_revision,
            "ip": ip,
        })

    @api.model
    def _pyb_precheck(self, tool_name, *, surface="mcp", key=None):
        if tool_name in _NOT_SUBMITTABLE:
            raise UserError(self.env._(
                "%(tool)s cannot be submitted as a background job.", tool=tool_name))
        meta = self.env["mcp.tool.mixin"]._tool_meta(tool_name)
        if not meta:
            raise UserError(self.env._("Unknown tool %(tool)s.", tool=tool_name))
        if surface not in meta["surfaces"]:
            raise UserError(self.env._(
                "Tool %(tool)s is not available on this surface.", tool=tool_name))
        if key and key.scope == "read" and (meta["writes"] or meta["has_side_effects"]):
            raise UserError(self.env._(
                "Tool %(tool)s writes data, but this key is read-only.", tool=tool_name))
        return meta

    @api.model
    def _for_handle(self, handle, user=None):
        user = user or self.env.user
        if not handle:
            return self.browse()
        return self.sudo().search(
            [("handle", "=", handle), ("user_id", "=", user.id)], limit=1)

    def _payload(self, include_result=False):
        self.ensure_one()
        payload = {
            "task": self.handle,
            "tool": self.tool_name,
            "status": self.state,
            "progress": round(self.progress, 2),
            "created": fields.Datetime.to_string(self.create_date),
            "started": fields.Datetime.to_string(self.started_at) if self.started_at else None,
            "finished": fields.Datetime.to_string(self.finished_at) if self.finished_at else None,
            "durationMs": self.duration_ms or None,
        }
        if self.state == "error":
            payload["error"] = self.error_message
        if include_result and self.state == "done":
            payload["result"] = self.result
        return payload

    def _cancel(self):
        self.ensure_one()
        if self.state == "queued":
            self.sudo().write({"state": "cancelled", "finished_at": fields.Datetime.now(),
                               "error_message": "Cancelled before it started."})
            return self._payload()
        payload = self._payload()
        if self.state == "running":
            self.sudo().write({"cancel_requested": True})
            payload["cancelRequested"] = True
        else:
            payload["cancelRequested"] = False
        return payload

    def action_cancel(self):
        for task in self:
            task._cancel()
        return True

    @api.model
    def _cron_drain(self):
        queued = self.sudo().search([("state", "=", "queued")], order="create_date",
                                    limit=_DRAIN_BATCH)
        for task in queued:
            if task.cancel_requested:
                task.write({"state": "cancelled", "finished_at": fields.Datetime.now(),
                            "error_message": "Cancelled before it started."})
            else:
                task._run_once()
            self.env.cr.commit()
        return True

    def _run_once(self):
        self.ensure_one()
        started = fields.Datetime.now()
        self.sudo().write({"state": "running", "started_at": started, "progress": 0.0})

        env = self.env(user=self.user_id.id, su=False)
        key = self.key_id.with_env(env) if self.key_id else None
        vals = {}
        try:
            payload = env["mcp.tool.mixin"]._dispatch(
                self.tool_name, self.arguments or {}, surface=self.surface,
                key=key, agent=self.agent_ref or None, user=env.user,
                ip=self.ip, protocol_revision=self.protocol_revision,
                method="tasks/run")
            vals.update(
                state="done", progress=100.0, result=self._pyb_jsonable(payload),
                changeset_id=(payload.get("changeset_id")
                              if isinstance(payload, dict) else False) or False)
        except (AccessError, UserError, ValidationError) as error:
            vals.update(state="error", error_message=_scrub_error(str(error))[:500])
        except Exception as error:
            _logger.exception("mcp.task %s (%s) failed", self.handle, self.tool_name)
            vals.update(state="error", error_message=_scrub_error(str(error))[:500])
        finished = fields.Datetime.now()
        vals["finished_at"] = finished
        vals["duration_ms"] = int((finished - started).total_seconds() * 1000)
        self.sudo().write(vals)
        return self.state

    @staticmethod
    def _pyb_jsonable(payload):
        if not isinstance(payload, dict):
            return payload
        return {k: v for k, v in payload.items() if not isinstance(v, models.BaseModel)}

    @api.model
    def _cron_trim(self):
        days = int(self.env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.log_retention_days", "90"))
        if days <= 0:
            return True
        cutoff = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        self.sudo().search([("state", "in", FINISHED),
                            ("create_date", "<", cutoff)]).unlink()
        return True

    def action_requeue(self):
        for task in self:
            if task.state not in FINISHED:
                raise UserError(self.env._("Only a finished task can be requeued."))
            task.sudo().write({
                "state": "queued", "result": False, "error_message": False,
                "started_at": False, "finished_at": False, "duration_ms": 0,
                "progress": 0.0, "cancel_requested": False, "changeset_id": False,
            })
        return True
