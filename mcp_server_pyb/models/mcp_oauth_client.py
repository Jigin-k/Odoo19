import secrets
import time
from urllib.parse import urlsplit

from odoo import api, fields, models

GRANT_TYPES_SUPPORTED = ["authorization_code", "refresh_token"]
RESPONSE_TYPES_SUPPORTED = ["code"]
TOKEN_ENDPOINT_AUTH_METHODS = ["none", "client_secret_post", "client_secret_basic"]
CONFIDENTIAL_METHODS = ("client_secret_post", "client_secret_basic")

_DCR_OPEN_PARAM = "mcp_server_pyb.oauth_dcr_open"


class DcrError(Exception):

    def __init__(self, error, description=None):
        self.error = error
        self.description = description or ""
        super().__init__(f"{error}: {self.description}")


def _redirect_uri_ok(uri):
    if not isinstance(uri, str) or not uri.strip():
        return False
    try:
        parts = urlsplit(uri.strip())
    except ValueError:
        return False
    if parts.fragment:
        return False
    if parts.scheme == "https" and parts.netloc:
        return True
    if parts.scheme == "http" and (parts.hostname or "") in ("127.0.0.1", "::1", "localhost"):
        return True
    return False


class McpOauthClient(models.Model):
    _name = "mcp.oauth.client"
    _description = "MCP OAuth Client Registration"
    _order = "create_date desc"

    name = fields.Char("Client Name", required=True)
    client_id = fields.Char(
        required=True, index=True, copy=False, readonly=True,
        default=lambda self: "mcpc_" + secrets.token_urlsafe(16))
    client_secret = fields.Char(
        readonly=True, copy=False, groups="base.group_system",
        help="Only issued for confidential clients; public clients (PKCE) get none.")
    client_id_issued_at = fields.Integer(readonly=True)
    client_secret_expires_at = fields.Integer(
        readonly=True, default=0, help="0 = does not expire (RFC 7591).")

    redirect_uris = fields.Text(
        required=True,
        help="Newline-separated. An authorize request's redirect_uri must match "
             "one of these exactly.")
    token_endpoint_auth_method = fields.Selection(
        [(m, m) for m in TOKEN_ENDPOINT_AUTH_METHODS], default="none")
    grant_types = fields.Char(default=" ".join(GRANT_TYPES_SUPPORTED))
    scope = fields.Char(default="mcp", help="Space-separated scopes this client may request.")
    software_id = fields.Char()
    software_version = fields.Char()

    active = fields.Boolean(default=True)
    token_ids = fields.One2many("mcp.oauth.token", "client_id_ref", string="Tokens")

    _client_id_uniq = models.Constraint(
        "UNIQUE (client_id)", "Duplicate OAuth client id.")

    @api.model
    def _dcr_register(self, metadata):
        if not isinstance(metadata, dict):
            raise DcrError("invalid_client_metadata", "The request body must be a JSON object.")

        if self.env["ir.config_parameter"].sudo().get_param(_DCR_OPEN_PARAM, "True") != "True":
            raise DcrError("registration_not_allowed",
                           "Open Dynamic Client Registration is disabled on this server.")

        raw_uris = metadata.get("redirect_uris")
        if not isinstance(raw_uris, list) or not raw_uris:
            raise DcrError("invalid_redirect_uri", "redirect_uris must be a non-empty array.")
        uris = [u.strip() for u in raw_uris if isinstance(u, str) and u.strip()]
        if not uris or any(not _redirect_uri_ok(u) for u in uris):
            raise DcrError("invalid_redirect_uri",
                           "Each redirect_uri must be an https:// URL or an http:// loopback URL.")

        auth_method = metadata.get("token_endpoint_auth_method") or "none"
        if auth_method not in TOKEN_ENDPOINT_AUTH_METHODS:
            raise DcrError("invalid_client_metadata",
                           f"Unsupported token_endpoint_auth_method {auth_method!r}.")

        grant_types = metadata.get("grant_types") or GRANT_TYPES_SUPPORTED
        if isinstance(grant_types, str):
            grant_types = grant_types.split()
        unknown = [g for g in grant_types if g not in GRANT_TYPES_SUPPORTED]
        if unknown:
            raise DcrError("invalid_client_metadata",
                           "Unsupported grant_types: %s." % ", ".join(unknown))

        vals = {
            "name": (metadata.get("client_name") or "MCP client").strip()[:200],
            "redirect_uris": "\n".join(uris),
            "token_endpoint_auth_method": auth_method,
            "grant_types": " ".join(grant_types),
            "scope": (metadata.get("scope") or "mcp").strip() or "mcp",
            "software_id": metadata.get("software_id"),
            "software_version": metadata.get("software_version"),
            "client_id_issued_at": int(time.time()),
            "client_secret_expires_at": 0,
        }
        if auth_method in CONFIDENTIAL_METHODS:
            vals["client_secret"] = secrets.token_urlsafe(32)

        client = self.create(vals)

        response = {
            "client_id": client.client_id,
            "client_id_issued_at": client.client_id_issued_at,
            "client_secret_expires_at": 0,
            "redirect_uris": uris,
            "token_endpoint_auth_method": auth_method,
            "grant_types": grant_types,
            "response_types": list(RESPONSE_TYPES_SUPPORTED),
            "client_name": client.name,
            "scope": client.scope,
        }
        if client.client_secret:
            response["client_secret"] = client.client_secret
        return response

    def _redirect_uri_allowed(self, uri):
        self.ensure_one()
        allowed = {u.strip() for u in (self.redirect_uris or "").splitlines() if u.strip()}
        return uri in allowed

    def _secret_matches(self, presented):
        self.ensure_one()
        stored = self.sudo().client_secret or ""
        if not stored or not presented:
            return False
        return secrets.compare_digest(stored, presented)
