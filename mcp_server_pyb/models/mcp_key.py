import hashlib
import hmac
import logging
import secrets

import psycopg2.errors

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..engine import ipmatch, ratelimit

_logger = logging.getLogger(__name__)

SCOPES = [
    ("read", "Read only"),
    ("read_write", "Read and write"),
]

TOKEN_PREFIX = "mcpk_"

_SECRET_STASH = {}


class McpKey(models.Model):
    _name = "mcp.key"
    _description = "MCP Bearer Key"
    _order = "create_date desc"
    _rec_name = "name"

    name = fields.Char(required=True, help="Human label, e.g. 'Claude Desktop - Finance'.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company,
        help="Leave empty to share this key across every company. Set one to "
             "keep it - and who may see/manage it here - private to that "
             "company's users; the key's own ORM calls are still bounded by "
             "'Acts As' user's own ACLs regardless.")
    user_id = fields.Many2one(
        "res.users", string="Acts As", required=True, default=lambda self: self.env.user,
        help="Every ORM call this key makes runs as this user, subject to that "
             "user's ACLs and record rules. The key can only ever narrow.")
    scope = fields.Selection(SCOPES, default="read", required=True)
    policy_id = fields.Many2one(
        "mcp.policy", string="Policy", ondelete="restrict", check_company=True,
        help="Resolved before any tool runs. Without one, a conservative "
             "read-only default applies.")

    key_hash = fields.Char(readonly=True, copy=False, index=True, groups="base.group_system")
    key_salt = fields.Char(readonly=True, copy=False, groups="base.group_system")
    last_four = fields.Char(
        readonly=True, copy=False, index=True,
        help="Last 4 chars, for the list view and as the _verify prefilter.")

    ip_allow = fields.Char(
        "IP Allowlist",
        help="Addresses and CIDR ranges this key may connect from, separated by "
             "commas or spaces - e.g. '203.0.113.4 10.0.0.0/8 2001:db8::/32'. "
             "Empty means any address. Host names are not accepted. Behind a "
             "reverse proxy, run Odoo with proxy_mode = True or every request "
             "looks like it comes from the proxy and the list will not do what "
             "you meant.")

    expiry = fields.Datetime(help="After this the key is rejected. Empty = no expiry.")
    last_used = fields.Datetime(readonly=True)
    use_count = fields.Integer(readonly=True, default=0)
    rotated_from_id = fields.Many2one("mcp.key", readonly=True)
    rotation_grace_until = fields.Datetime(
        readonly=True,
        help="A rotated-away secret keeps working until this moment.")
    prev_key_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    prev_key_salt = fields.Char(readonly=True, copy=False, groups="base.group_system")
    prev_last_four = fields.Char(
        readonly=True, copy=False, index=True,
        help="Last 4 chars of the pre-rotation secret. Without it the _verify "
             "prefilter - which keys on last_four - could never find the old "
             "secret after a rotation, and the grace window was unreachable.")

    bucket_level = fields.Float(readonly=True, copy=False)
    bucket_updated = fields.Float(readonly=True, copy=False)

    log_ids = fields.One2many("mcp.log", "key_id", string="Calls")

    @api.model_create_multi
    def create(self, vals_list):
        keys = super().create(vals_list)
        for key in keys:
            key._mint_secret()
        return keys

    def _mint_secret(self):
        self.ensure_one()
        raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
        salt = secrets.token_hex(16)
        self.sudo().write({
            "key_hash": self._hash(raw, salt),
            "key_salt": salt,
            "last_four": raw[-4:],
        })
        _SECRET_STASH[(self.env.cr.dbname, self.id)] = raw
        return raw

    @staticmethod
    def _hash(raw, salt):
        return hashlib.sha256(f"{salt}${raw}".encode()).hexdigest()

    def action_rotate(self):
        self.ensure_one()
        grace_hours = int(self.env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.rotation_grace_hours", "24"))
        self.sudo().write({
            "prev_key_hash": self.key_hash,
            "prev_key_salt": self.key_salt,
            "prev_last_four": self.last_four,
            "rotation_grace_until": fields.Datetime.add(
                fields.Datetime.now(), hours=grace_hours),
        })
        self._mint_secret()
        return self._show_secret_action()

    def _show_secret_action(self):
        self.ensure_one()
        secret = _SECRET_STASH.pop((self.env.cr.dbname, self.id), False)
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("API Key Ready"),
            "res_model": "mcp.key.show",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_name": self.name,
                "default_secret": secret,
            },
        }

    @api.model
    def _verify(self, presented, ip=None):
        presented = (presented or "").strip()
        if not presented.startswith(TOKEN_PREFIX):
            return self.browse()
        now = fields.Datetime.now()
        tail = presented[-4:]
        candidates = self.sudo().search(
            ["|", ("last_four", "=", tail), ("prev_last_four", "=", tail)])
        for key in candidates:
            if key.expiry and key.expiry < now:
                continue
            current = (key.key_hash and key.key_salt and hmac.compare_digest(
                key.key_hash, self._hash(presented, key.key_salt)))
            in_grace = (key.prev_key_hash and key.prev_key_salt
                        and key.rotation_grace_until and key.rotation_grace_until >= now
                        and hmac.compare_digest(
                            key.prev_key_hash,
                            self._hash(presented, key.prev_key_salt)))
            if not (current or in_grace):
                continue
            if not key._ip_allowed(ip):
                _logger.warning(
                    "mcp.key %s (%s): valid secret refused, %s is not in its IP "
                    "allowlist", key.id, key.name, ip or "an unreadable address")
                continue
            key._touch(now)
            return key
        return self.browse()

    def _ip_allowed(self, ip):
        self.ensure_one()
        return ipmatch.matches(self.ip_allow, ip)

    def _touch(self, now=None):
        self.ensure_one()
        now = now or fields.Datetime.now()
        if self.last_used and (now - self.last_used).total_seconds() < 60:
            return
        new_count = (self.use_count or 0) + 1
        try:
            with self.env.registry.cursor() as cr:
                cr.execute("SET LOCAL lock_timeout = '3s'")
                cr.execute(
                    "UPDATE mcp_key SET last_used = %s, use_count = %s WHERE id = %s",
                    [now, new_count, self.id])
                cr.commit()
        except psycopg2.Error as exc:
            _logger.debug("mcp.key %s: use bump skipped (%s)", self.id, exc.__class__.__name__)
            return
        self.invalidate_recordset(["last_used", "use_count"])

    def _check_rate_limit(self, cost=1.0):
        self.ensure_one()
        policy = self.sudo().policy_id
        per_minute = policy.rate_limit_per_minute if policy else 120
        burst = policy.rate_limit_burst if policy else 0
        try:
            with self.env.registry.cursor() as cr:
                cr.execute("SET LOCAL lock_timeout = '3s'")
                cr.execute(
                    "SELECT bucket_level, bucket_updated FROM mcp_key "
                    "WHERE id = %s FOR UPDATE", [self.id])
                row = cr.fetchone()
                level, updated = row if row else (None, None)
                bucket = ratelimit.bucket_from_policy(
                    per_minute, burst, {"level": level, "updated": updated})
                allowed, retry_after, _level = bucket.consume(cost)
                state = bucket.as_state()
                cr.execute(
                    "UPDATE mcp_key SET bucket_level = %s, bucket_updated = %s "
                    "WHERE id = %s", [state["level"], state["updated"], self.id])
                cr.commit()
        except psycopg2.Error as exc:
            _logger.warning(
                "mcp.key %s: rate-limit bucket update skipped (%s), allowing this call",
                self.id, exc.__class__.__name__)
            return True, 0.0
        self.invalidate_recordset(["bucket_level", "bucket_updated"])
        return allowed, retry_after

    @api.constrains("ip_allow")
    def _check_ip_allow(self):
        for key in self:
            try:
                ipmatch.parse(key.ip_allow)
            except ValueError as bad:
                raise ValidationError(self.env._(
                    "'%s' is not an IP address or CIDR range. Use forms like "
                    "203.0.113.4, 10.0.0.0/8 or 2001:db8::/32 - host names are "
                    "not accepted.", str(bad))) from None

    @api.constrains("scope", "policy_id")
    def _check_scope_vs_policy(self):
        for key in self:
            if key.scope == "read" and key.policy_id and (
                    key.policy_id.can_create or key.policy_id.can_write
                    or key.policy_id.can_unlink):
                raise ValidationError(self.env._(
                    "Key '%s' is read-only but its policy grants write. A key "
                    "can only narrow its policy, never widen it.", key.name))
