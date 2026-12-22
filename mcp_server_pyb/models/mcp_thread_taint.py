from odoo import api, fields, models

from ..engine import provenance

_MAX_SOURCES = 20


class McpThreadTaint(models.Model):
    _name = "mcp.thread.taint"
    _description = "MCP Thread Taint (per principal, TTL)"
    _order = "expire_at desc"
    _rec_name = "principal"

    principal = fields.Char(
        required=True, index=True,
        help="'key:<id>' for a bearer key, 'user:<id>' for an OAuth / keyless caller.")
    level = fields.Char(default=provenance.UNTRUSTED)
    source_ids = fields.Json(
        help="[{res_model, res_id, field, snippet}] - what introduced the taint, "
             "so the approval screen can name it.")
    expire_at = fields.Datetime(index=True)

    _principal_uniq = models.Constraint(
        "UNIQUE (principal)", "One taint row per principal.")

    @api.model
    def _principal_key(self, key=None, user=None):
        if key:
            return "key:%s" % key.id
        uid = user.id if user else self.env.uid
        return "user:%s" % uid

    @api.model
    def _ttl_minutes(self):
        return int(self.env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.session_ttl_minutes", "120")) or 120

    @api.model
    def _load(self, key=None, user=None):
        taint = provenance.ThreadTaint()
        row = self.sudo().search([
            ("principal", "=", self._principal_key(key, user)),
            ("expire_at", ">", fields.Datetime.now()),
        ], limit=1)
        if row:
            taint.level = row.level or provenance.UNTRUSTED
            taint.sources = list(row.source_ids or [])
        return taint

    @api.model
    def _mark(self, key=None, user=None, sources=None):
        sources = list(sources or [])
        principal = self._principal_key(key, user)
        expire_at = fields.Datetime.add(fields.Datetime.now(), minutes=self._ttl_minutes())

        def _merge_into(row):
            row.write({
                "level": provenance.UNTRUSTED,
                "source_ids": (list(row.source_ids or []) + sources)[-_MAX_SOURCES:],
                "expire_at": expire_at,
            })

        row = self.sudo().search([("principal", "=", principal)], limit=1)
        if row:
            _merge_into(row)
            return
        try:
            with self.env.cr.savepoint():
                self.sudo().create({
                    "principal": principal, "level": provenance.UNTRUSTED,
                    "source_ids": sources[-_MAX_SOURCES:], "expire_at": expire_at,
                })
        except Exception:
            row = self.sudo().search([("principal", "=", principal)], limit=1)
            if row:
                _merge_into(row)

    @api.model
    def _clear(self, key=None, user=None):
        self.sudo().search(
            [("principal", "=", self._principal_key(key, user))]).unlink()

    @api.model
    def _cron_gc(self):
        self.sudo().search([("expire_at", "<", fields.Datetime.now())]).unlink()
        return True
