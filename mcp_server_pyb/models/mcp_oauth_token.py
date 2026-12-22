import base64
import hashlib
import hmac
import secrets
from datetime import timedelta

from odoo import api, fields, models

KINDS = [
    ("code", "Authorization code"),
    ("access", "Access token"),
    ("refresh", "Refresh token"),
]

CODE_TTL = 60
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 24 * 3600


class OAuthError(Exception):

    def __init__(self, error, description=None):
        self.error = error
        self.description = description or ""
        super().__init__(f"{error}: {self.description}")


class McpOauthToken(models.Model):
    _name = "mcp.oauth.token"
    _description = "MCP OAuth Token"
    _order = "create_date desc"
    _rec_name = "kind"

    kind = fields.Selection(KINDS, required=True, index=True)
    token_hash = fields.Char(required=True, index=True, copy=False, groups="base.group_system")
    client_id_ref = fields.Many2one("mcp.oauth.client", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    scope = fields.Char(default="mcp")

    redirect_uri = fields.Char()
    code_challenge = fields.Char(help="PKCE S256 challenge; the token call must present the verifier.")
    code_challenge_method = fields.Char(default="S256")

    expires_at = fields.Datetime(required=True, index=True)
    used_at = fields.Datetime(help="Auth codes are single-use; set on redemption.")
    revoked = fields.Boolean(default=False, index=True)
    rotated_to_id = fields.Many2one("mcp.oauth.token", readonly=True)
    parent_code_id = fields.Many2one("mcp.oauth.token", readonly=True,
                                     help="The auth code an access/refresh pair came from.")

    @staticmethod
    def _hash(raw):
        return hashlib.sha256((raw or "").encode()).hexdigest()

    @api.model
    def _new_secret(self, prefix):
        return f"{prefix}_{secrets.token_urlsafe(32)}"

    @staticmethod
    def _pkce_s256_ok(verifier, challenge):
        if not verifier or not challenge:
            return False
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        return hmac.compare_digest(expected, challenge)

    @api.model
    def _issue_code(self, client, user, redirect_uri, code_challenge, scope="mcp"):
        raw = self._new_secret("mcpcode")
        self.sudo().create({
            "kind": "code",
            "token_hash": self._hash(raw),
            "client_id_ref": client.id,
            "user_id": user.id,
            "scope": scope or "mcp",
            "redirect_uri": redirect_uri,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "expires_at": fields.Datetime.now() + timedelta(seconds=CODE_TTL),
        })
        return raw

    def _mint_pair(self, client, user, scope, parent_code_id):
        now = fields.Datetime.now()
        access_raw = self._new_secret("mcpat")
        refresh_raw = self._new_secret("mcprt")
        common = {
            "client_id_ref": client.id,
            "user_id": user.id,
            "scope": scope or "mcp",
            "parent_code_id": parent_code_id,
        }
        self.sudo().create(dict(
            common, kind="access", token_hash=self._hash(access_raw),
            expires_at=now + timedelta(seconds=ACCESS_TTL)))
        refresh = self.sudo().create(dict(
            common, kind="refresh", token_hash=self._hash(refresh_raw),
            expires_at=now + timedelta(seconds=REFRESH_TTL)))
        return access_raw, refresh_raw, refresh

    def _revoke_family(self):
        self.ensure_one()
        code_id = self.id if self.kind == "code" else (self.parent_code_id.id or self.id)
        family = self.sudo().search(
            ["|", ("id", "=", code_id), ("parent_code_id", "=", code_id)])
        family.write({"revoked": True})

    @api.model
    def _redeem_code(self, raw_code, code_verifier, redirect_uri, client):
        row = self.sudo().search([
            ("kind", "=", "code"),
            ("token_hash", "=", self._hash(raw_code)),
            ("client_id_ref", "=", client.id),
        ], limit=1)
        if not row:
            raise OAuthError("invalid_grant", "Unknown authorization code.")
        if row.used_at or row.revoked:
            row._revoke_family()
            raise OAuthError("invalid_grant", "Authorization code already used.")
        if row.expires_at and row.expires_at < fields.Datetime.now():
            raise OAuthError("invalid_grant", "Authorization code expired.")
        if (redirect_uri or "") != (row.redirect_uri or ""):
            raise OAuthError("invalid_grant", "redirect_uri does not match the authorization request.")
        if not self._pkce_s256_ok(code_verifier, row.code_challenge):
            raise OAuthError("invalid_grant", "PKCE verification failed.")

        row.used_at = fields.Datetime.now()
        access_raw, refresh_raw, _refresh = self._mint_pair(
            client, row.user_id, row.scope, row.id)
        return access_raw, refresh_raw, ACCESS_TTL, row.scope or "mcp"

    @api.model
    def _rotate_refresh(self, raw_refresh, client):
        row = self.sudo().search([
            ("kind", "=", "refresh"),
            ("token_hash", "=", self._hash(raw_refresh)),
            ("client_id_ref", "=", client.id),
        ], limit=1)
        if not row:
            raise OAuthError("invalid_grant", "Unknown refresh token.")
        if row.rotated_to_id:
            row._revoke_family()
            raise OAuthError("invalid_grant", "Refresh token already used.")
        if row.revoked:
            raise OAuthError("invalid_grant", "Refresh token revoked.")
        if row.expires_at and row.expires_at < fields.Datetime.now():
            raise OAuthError("invalid_grant", "Refresh token expired.")

        access_raw, refresh_raw, new_refresh = self._mint_pair(
            client, row.user_id, row.scope, row.parent_code_id.id)
        row.write({"revoked": True, "rotated_to_id": new_refresh.id})
        return access_raw, refresh_raw, ACCESS_TTL, row.scope or "mcp"

    @api.model
    def _verify_access(self, raw_token):
        row = self.sudo().search([
            ("kind", "=", "access"),
            ("token_hash", "=", self._hash(raw_token)),
            ("revoked", "=", False),
        ], limit=1)
        if not row or (row.expires_at and row.expires_at < fields.Datetime.now()):
            return self.browse()
        return row

    @api.model
    def _revoke_raw(self, raw_token):
        rows = self.sudo().search([
            ("kind", "in", ("access", "refresh")),
            ("token_hash", "=", self._hash(raw_token)),
        ])
        if rows:
            rows.write({"revoked": True})
        return True

    def action_revoke(self):
        self.write({"revoked": True})
        return True

    @api.model
    def _cron_gc(self):
        now = fields.Datetime.now()
        self.sudo().search([
            ("kind", "=", "code"),
            "|", ("used_at", "!=", False), ("expires_at", "<", now - timedelta(hours=1)),
        ]).unlink()
        self.sudo().search([
            ("kind", "in", ("access", "refresh")),
            "|", ("revoked", "=", True), ("expires_at", "<", now - timedelta(days=1)),
        ]).unlink()
        return True
