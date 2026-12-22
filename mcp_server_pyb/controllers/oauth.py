import base64
import binascii
import json
import logging
from urllib.parse import urlencode

from odoo import http
from odoo.http import request

from ..models.mcp_oauth_client import DcrError
from ..models.mcp_oauth_token import OAuthError

_logger = logging.getLogger(__name__)

_CORS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Methods", "POST, OPTIONS"),
    ("Access-Control-Allow-Headers", "Authorization, Content-Type"),
    ("Access-Control-Max-Age", "86400"),
]

_DCR_ERROR_STATUS = {
    "registration_not_allowed": 403,
    "invalid_redirect_uri": 400,
    "invalid_client_metadata": 400,
}


def _json(payload, status=200, extra_headers=None):
    return request.make_json_response(
        payload, status=status, headers=_CORS + (extra_headers or []))


def _preflight():
    return request.make_response("", status=204, headers=_CORS)


def _mcp_enabled():
    return request.env["ir.config_parameter"].sudo().get_param(
        "mcp_server_pyb.enabled", "True") == "True"


def _oauth_enabled():
    return _mcp_enabled() and request.env["ir.config_parameter"].sudo().get_param(
        "mcp_server_pyb.oauth_enabled", "True") == "True"


class McpOAuth(http.Controller):

    @http.route("/mcp/oauth/register", type="http", auth="none", csrf=False,
                methods=["POST", "OPTIONS"], save_session=False, readonly=False)
    def register(self, **kw):
        if request.httprequest.method == "OPTIONS":
            return _preflight()
        if not _oauth_enabled():
            return _json({"error": "access_denied",
                          "error_description": "OAuth 2.1 is disabled on this server."}, 403)
        raw = request.httprequest.get_data(as_text=True) or ""
        try:
            metadata = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return _json({"error": "invalid_client_metadata",
                          "error_description": "Request body is not valid JSON."}, 400)
        try:
            response = request.env["mcp.oauth.client"].sudo()._dcr_register(metadata)
        except DcrError as err:
            return _json({"error": err.error, "error_description": err.description},
                         _DCR_ERROR_STATUS.get(err.error, 400))
        return _json(response, 201)

    @http.route("/mcp/oauth/authorize", type="http", auth="public", csrf=False,
                methods=["GET", "POST"], readonly=False)
    def authorize(self, **kw):
        if not _oauth_enabled():
            return self._error_page("temporarily_unavailable",
                                    "OAuth 2.1 is disabled on this server.")

        client_id = (kw.get("client_id") or "").strip()
        redirect_uri = (kw.get("redirect_uri") or "").strip()
        response_type = (kw.get("response_type") or "").strip()
        code_challenge = (kw.get("code_challenge") or "").strip()
        code_challenge_method = (kw.get("code_challenge_method") or "").strip()
        state = kw.get("state") or ""
        scope = "mcp"

        client = request.env["mcp.oauth.client"].sudo().search(
            [("client_id", "=", client_id)], limit=1) if client_id else None

        if not client:
            return self._error_page("invalid_client",
                                    "Unknown client_id. Register the client first.")
        if not redirect_uri or not client._redirect_uri_allowed(redirect_uri):
            return self._error_page(
                "invalid_request",
                "redirect_uri is missing or is not registered for this client.")

        if response_type != "code":
            return self._redirect_back(redirect_uri, state, error="unsupported_response_type")
        if not code_challenge or code_challenge_method != "S256":
            return self._redirect_back(
                redirect_uri, state, error="invalid_request",
                error_description="PKCE with code_challenge_method=S256 is required.")

        uid = request.session.uid
        if not uid or request.env.user._is_public():
            login_url = "/web/login?" + urlencode({
                "redirect": request.httprequest.full_path,
            })
            return request.redirect(login_url, local=True)

        user = request.env.user

        if request.httprequest.method == "POST":
            if not request.validate_csrf(kw.get("csrf_token")):
                return self._error_page("invalid_request", "Invalid or expired form token.")
            decision = kw.get("decision")
            if decision == "approve":
                granted_scope = "mcp" if kw.get("allow_write") else "mcp:read"
                code = request.env["mcp.oauth.token"].sudo()._issue_code(
                    client, user, redirect_uri, code_challenge, granted_scope)
                return self._redirect_back(redirect_uri, state, code=code)
            return self._redirect_back(redirect_uri, state, error="access_denied")

        return request.render("mcp_server_pyb.oauth_consent", {
            "client_name": client.name,
            "db_name": request.db,
            "user_login": user.login,
            "user_name": user.name,
            "scope": scope,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "response_type": "code",
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
            "state": state,
            "csrf_token": request.csrf_token(),
            "no_header": True,
            "no_footer": True,
        })

    @http.route("/mcp/oauth/token", type="http", auth="none", csrf=False,
                methods=["POST", "OPTIONS"], save_session=False, readonly=False)
    def token(self, **kw):
        if request.httprequest.method == "OPTIONS":
            return _preflight()
        if not _oauth_enabled():
            return _json({"error": "invalid_request",
                          "error_description": "OAuth 2.1 is disabled on this server."}, 400)

        no_store = [("Cache-Control", "no-store"), ("Pragma", "no-cache")]
        try:
            client = self._authenticate_client(kw)
            grant_type = kw.get("grant_type")
            Token = request.env["mcp.oauth.token"].sudo()

            if grant_type == "authorization_code":
                access, refresh, expires_in, granted_scope = Token._redeem_code(
                    kw.get("code") or "", kw.get("code_verifier") or "",
                    (kw.get("redirect_uri") or "").strip(), client)
            elif grant_type == "refresh_token":
                access, refresh, expires_in, granted_scope = Token._rotate_refresh(
                    kw.get("refresh_token") or "", client)
            else:
                return _json({"error": "unsupported_grant_type"}, 400, no_store)
        except OAuthError as err:
            status = 401 if err.error == "invalid_client" else 400
            headers = no_store + ([("WWW-Authenticate", 'Basic realm="mcp"')]
                                  if err.error == "invalid_client" else [])
            return _json({"error": err.error, "error_description": err.description},
                         status, headers)

        return _json({
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": expires_in,
            "refresh_token": refresh,
            "scope": granted_scope,
        }, 200, no_store)

    @http.route("/mcp/oauth/revoke", type="http", auth="none", csrf=False,
                methods=["POST", "OPTIONS"], save_session=False, readonly=False)
    def revoke(self, **kw):
        if request.httprequest.method == "OPTIONS":
            return _preflight()
        token = kw.get("token")
        if token:
            request.env["mcp.oauth.token"].sudo()._revoke_raw(token)
        return request.make_response("", status=200, headers=_CORS)

    def _authenticate_client(self, kw):
        client_id, secret = self._client_credentials(kw)
        if not client_id:
            raise OAuthError("invalid_client", "No client_id presented.")
        client = request.env["mcp.oauth.client"].sudo().search(
            [("client_id", "=", client_id)], limit=1)
        if not client:
            raise OAuthError("invalid_client", "Unknown client_id.")
        if client.token_endpoint_auth_method == "none":
            return client
        if not client._secret_matches(secret or ""):
            raise OAuthError("invalid_client", "Client authentication failed.")
        return client

    @staticmethod
    def _client_credentials(kw):
        auth = request.httprequest.headers.get("Authorization", "")
        if auth[:6].lower() == "basic ":
            try:
                decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
                cid, _, csecret = decoded.partition(":")
                if cid:
                    return cid, csecret
            except (binascii.Error, ValueError):
                pass
        return (kw.get("client_id") or "").strip(), kw.get("client_secret")

    @staticmethod
    def _redirect_back(redirect_uri, state, **params):
        if state:
            params["state"] = state
        sep = "&" if "?" in redirect_uri else "?"
        return request.redirect(redirect_uri + sep + urlencode(params), local=False)

    @staticmethod
    def _error_page(error, description):
        return request.render("mcp_server_pyb.oauth_error", {
            "error": error,
            "error_description": description,
            "no_header": True,
            "no_footer": True,
        })
