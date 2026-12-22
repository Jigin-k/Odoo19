import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class McpWellKnown(http.Controller):

    def _base(self):
        params = request.env["ir.config_parameter"].sudo()
        configured = params.get_param("mcp_server_pyb.public_url")
        if configured:
            resource = configured
        else:
            resource = request.httprequest.host_url.rstrip("/") + "/mcp"
            _logger.warning(
                "mcp_server_pyb.public_url is not set - the OAuth protected-resource "
                "metadata is falling back to %r, which must match the URL clients "
                "connect to exactly. Set it in Settings > MCP Server.", resource)
        issuer = resource
        for suffix in ("/mcp/", "/mcp"):
            if issuer.endswith(suffix):
                issuer = issuer[: -len(suffix)]
                break
        issuer = issuer or request.httprequest.host_url.rstrip("/")
        return resource, issuer

    @http.route(["/.well-known/oauth-protected-resource",
                 "/.well-known/oauth-protected-resource/mcp"],
                type="http", auth="none", csrf=False, methods=["GET", "OPTIONS"])
    def protected_resource(self, **kw):
        resource, issuer = self._base()
        return request.make_json_response({
            "resource": resource,
            "authorization_servers": [issuer],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["mcp", "mcp:read"],
            "resource_documentation": "https://www.pybeans.com",
        })

    @http.route(["/.well-known/oauth-authorization-server",
                 "/.well-known/oauth-authorization-server/mcp"],
                type="http", auth="none", csrf=False, methods=["GET", "OPTIONS"])
    def authorization_server(self, **kw):
        _resource, issuer = self._base()
        return request.make_json_response({
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/mcp/oauth/authorize",
            "token_endpoint": f"{issuer}/mcp/oauth/token",
            "registration_endpoint": f"{issuer}/mcp/oauth/register",
            "revocation_endpoint": f"{issuer}/mcp/oauth/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "scopes_supported": ["mcp", "mcp:read"],
        })
