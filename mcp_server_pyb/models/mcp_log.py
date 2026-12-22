from odoo import api, fields, models

STATUSES = [
    ("ok", "OK"),
    ("error", "Error"),
    ("denied", "Denied"),
    ("approval_required", "Approval required"),
    ("rate_limited", "Rate limited"),
]


class McpLog(models.Model):
    _name = "mcp.log"
    _description = "MCP Call Log"
    _order = "create_date desc"
    _rec_name = "tool_name"

    key_id = fields.Many2one("mcp.key", ondelete="set null", index=True)
    company_id = fields.Many2one("res.company", index=True)
    agent_ref = fields.Char(index=True, help="pyb.ai.agent name for Copilot / scheduled calls.")
    surface = fields.Selection(
        [("mcp", "MCP client"), ("copilot", "Copilot"), ("agent", "Scheduled agent"),
         ("share", "Public share")], index=True)
    user_id = fields.Many2one("res.users", index=True)

    tool_name = fields.Char(index=True)
    method = fields.Char(help="The JSON-RPC method, e.g. tools/call.")
    protocol_revision = fields.Char()
    arguments = fields.Json(help="Captured only when payload logging is on; password-shaped keys redacted.")
    status = fields.Selection(STATUSES, index=True)
    error_message = fields.Char()
    result_bytes = fields.Integer()
    result_rows = fields.Integer()
    duration_ms = fields.Integer()
    changeset_id = fields.Many2one("mcp.changeset", ondelete="set null")
    ip = fields.Char()

    @api.model
    def _record(self, **vals):
        redacted = self._redact(vals.get("arguments"))
        vals = dict(vals, arguments=redacted)
        if "company_id" not in vals and vals.get("user_id"):
            vals["company_id"] = self.env["res.users"].sudo().browse(
                vals["user_id"]).company_id.id
        return self.sudo().create(vals)

    @staticmethod
    def _redact(arguments):
        if not isinstance(arguments, dict):
            return arguments
        bad = ("password", "passwd", "secret", "token", "api_key", "apikey", "authorization")
        return {k: ("***" if any(b in k.lower() for b in bad) else v)
                for k, v in arguments.items()}

    @api.model
    def _cron_trim(self):
        days = int(self.env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.log_retention_days", "90"))
        if days <= 0:
            return True
        cutoff = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        self.sudo().search([("create_date", "<", cutoff)]).unlink()
        return True
