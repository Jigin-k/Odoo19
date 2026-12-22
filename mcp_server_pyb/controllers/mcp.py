import json
import logging

from odoo import http
from odoo.http import request

from ..engine import jsonrpc, protocol
from ..engine.ratelimit import SlidingWindowLimiter

_logger = logging.getLogger(__name__)

_KNOWN_METHODS = {
    "initialize", "notifications/initialized", "ping",
    "tools/list", "tools/call",
    "resources/list", "resources/read", "resources/templates/list",
    "prompts/list", "prompts/get",
    "tasks/get", "tasks/update", "tasks/cancel", "tasks/list", "tasks/result",
    "completion/complete",
}

_MAX_BODY_BYTES = 8 * 1024 * 1024

_IP_WINDOW_SECONDS = 60
_IP_MAX_REQUESTS = 600
_ip_limiter = SlidingWindowLimiter(_IP_WINDOW_SECONDS)


class McpController(http.Controller):

    @http.route("/mcp", type="http", auth="none", csrf=False, save_session=False,
                readonly=False, methods=["POST", "GET", "DELETE", "OPTIONS"])
    def mcp(self, **kw):
        if request.httprequest.method == "OPTIONS":
            return self._cors_preflight()
        if request.httprequest.method == "GET":
            return self._json({"error": "Use POST for JSON-RPC on this endpoint."}, status=405)
        if request.httprequest.method == "DELETE":
            return request.make_response("", status=204)

        if not self._enabled():
            return self._json({"error": "The MCP endpoint is disabled."}, status=503)

        origin_error = self._check_origin()
        if origin_error:
            return self._json({"error": origin_error}, status=403)

        if _ip_limiter.is_limited(request.httprequest.remote_addr or "?", _IP_MAX_REQUESTS):
            return self._json({"error": "Too many requests from this address."}, status=429)

        length = request.httprequest.content_length or 0
        if length > _MAX_BODY_BYTES:
            return self._json({"error": "Request body too large."}, status=413)
        request.httprequest.max_content_length = _MAX_BODY_BYTES
        try:
            raw = request.httprequest.get_data(as_text=True) or ""
        except Exception:
            return self._json({"error": "Request body too large."}, status=413)

        try:
            requests_, is_batch = jsonrpc.parse(raw)
        except jsonrpc.JsonRpcError as error:
            return self._json(jsonrpc.error_response(None, error), status=200)

        revision = protocol.negotiate(
            request.httprequest.headers.get("MCP-Protocol-Version"),
            self._peek_client_version(requests_),
        )

        principal_user, principal_key = self.authenticate_request()
        responses = []
        for req in requests_:
            responses.append(self._handle(req, revision, principal_user, principal_key))

        body = jsonrpc.serialise(responses, is_batch)
        headers = [("MCP-Protocol-Version", revision)]
        if not body:
            return request.make_response("", status=202, headers=headers)
        return request.make_response(body, status=200, headers=[
            ("Content-Type", "application/json"), *headers])

    def _handle(self, req, revision, principal_user, principal_key):
        if req.method is None:
            return jsonrpc.error_response(req.id, jsonrpc.INVALID_REQUEST)
        readonly = (bool(principal_key) and principal_key.scope == "read") \
            or getattr(request, "_mcp_readonly", False)
        try:
            if req.method not in _KNOWN_METHODS:
                raise jsonrpc.JsonRpcError(jsonrpc.METHOD_NOT_FOUND, f"Unknown method {req.method!r}")

            if req.method == "initialize":
                result = protocol.initialize_result(
                    revision, instructions=self._session_instructions(principal_user))
            elif req.method == "notifications/initialized":
                return None
            elif req.method == "ping":
                result = {}
            elif req.method == "tools/list":
                self._require_auth(principal_user)
                result = {"tools": request.env["mcp.tool.mixin"].sudo()._list_tools(
                    surface="mcp", readonly=readonly)}
            elif req.method == "tools/call":
                self._require_auth(principal_user)
                result = self._tools_call(req.params, revision, principal_user,
                                          principal_key, readonly)
            elif req.method == "resources/list":
                self._require_auth(principal_user)
                result = {"resources": request.env["mcp.resource"].sudo()._list()}
            elif req.method == "resources/templates/list":
                self._require_auth(principal_user)
                result = {"resourceTemplates": request.env["mcp.resource"].sudo()._templates()}
            elif req.method == "resources/read":
                self._require_auth(principal_user)
                result = self._resources_read(req.params, principal_user)
            elif req.method == "prompts/list":
                self._require_auth(principal_user)
                result = {"prompts": request.env["mcp.prompt"].sudo()._list(surface="mcp")}
            elif req.method == "prompts/get":
                self._require_auth(principal_user)
                result = self._prompts_get(req.params)
            elif req.method in ("tasks/get", "tasks/list", "tasks/cancel", "tasks/result"):
                self._require_auth(principal_user)
                result = self._tasks(req.method, req.params, principal_user)
            elif req.method == "tasks/update":
                raise jsonrpc.JsonRpcError(
                    jsonrpc.INVALID_PARAMS,
                    "Task state is server-owned; use tasks/cancel to stop one.")
            else:
                raise jsonrpc.JsonRpcError(
                    jsonrpc.METHOD_NOT_FOUND,
                    f"{req.method} is recognised but not implemented by this server")

            if req.is_notification:
                return None
            return jsonrpc.result_response(req.id, result)
        except jsonrpc.JsonRpcError as error:
            return jsonrpc.error_response(req.id, error)
        except NotImplementedError as error:
            return jsonrpc.error_response(req.id, jsonrpc.METHOD_NOT_FOUND, str(error))
        except Exception:
            _logger.exception("MCP method %s failed", req.method)
            return jsonrpc.error_response(req.id, jsonrpc.INTERNAL_ERROR)

    def _tools_call(self, params, revision, principal_user, principal_key, readonly=False):
        params = params or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not name:
            raise jsonrpc.JsonRpcError(jsonrpc.INVALID_PARAMS, "tools/call requires 'name'")
        env = request.env(user=principal_user.id)
        key = principal_key.with_env(env) if principal_key else None
        try:
            payload = env["mcp.tool.mixin"]._dispatch(
                name, arguments, surface="mcp", key=key, user=env.user, readonly=readonly,
                ip=request.httprequest.remote_addr, protocol_revision=revision)
        except NotImplementedError as error:
            raise jsonrpc.JsonRpcError(jsonrpc.METHOD_NOT_FOUND, str(error)) from error
        content = [{"type": "text", "text": json.dumps(payload, default=str, indent=2)}]
        return protocol.shape_tool_call_result(
            revision, {"content": content, "structuredContent": payload})

    def _tasks(self, method, params, principal_user):
        params = params or {}
        env = request.env(user=principal_user.id)
        Task = env["mcp.task"]

        if method == "tasks/list":
            rows = Task.sudo().search([("user_id", "=", principal_user.id)], limit=50)
            return {"tasks": [row._payload() for row in rows]}

        handle = params.get("taskId") or params.get("task") or params.get("id")
        if not handle:
            raise jsonrpc.JsonRpcError(jsonrpc.INVALID_PARAMS, f"{method} requires 'taskId'")
        task = Task._for_handle(handle, user=principal_user)
        if not task:
            raise jsonrpc.JsonRpcError(jsonrpc.INVALID_PARAMS, f"Unknown task {handle!r}")
        if method == "tasks/cancel":
            return task._cancel()
        return task._payload(include_result=True)

    def _resources_read(self, params, principal_user):
        params = params or {}
        uri = params.get("uri")
        if not uri:
            raise jsonrpc.JsonRpcError(jsonrpc.INVALID_PARAMS, "resources/read requires 'uri'")
        env = request.env(user=principal_user.id)
        return {"contents": [env["mcp.resource"]._resolve(uri)]}

    def _prompts_get(self, params):
        params = params or {}
        name = params.get("name")
        if not name:
            raise jsonrpc.JsonRpcError(jsonrpc.INVALID_PARAMS, "prompts/get requires 'name'")
        prompt = request.env["mcp.prompt"].sudo().search(
            [("name", "=", name), ("surface_mcp", "=", True)], limit=1)
        if not prompt:
            raise jsonrpc.JsonRpcError(jsonrpc.INVALID_PARAMS, f"Unknown prompt {name!r}")
        return prompt._render(params.get("arguments") or {})

    @staticmethod
    def _session_instructions(principal_user):
        if not principal_user:
            return None
        user = principal_user
        companies = user.company_ids.mapped("name") or [user.company_id.name]
        return (
            "You are connected to Odoo as %(name)s <%(login)s> (uid %(uid)s). "
            "Calls run with this user's permissions and record rules. "
            "Active company: %(company)s. Allowed companies: %(companies)s. "
            "Timezone: %(tz)s. All datetimes in tool arguments and results are "
            "UTC in ISO-8601 ('YYYY-MM-DDTHH:MM:SS'); convert to the user's "
            "timezone only for display." % {
                "name": user.name, "login": user.login, "uid": user.id,
                "company": user.company_id.name,
                "companies": ", ".join(companies), "tz": user.tz or "UTC",
            })

    @staticmethod
    def authenticate_request():
        env = request.env
        request._mcp_readonly = False
        empty_user = env["res.users"].sudo().browse()
        empty_key = env["mcp.key"].sudo().browse()

        header = request.httprequest.headers.get("Authorization", "")
        if header[:7].lower() != "bearer ":
            return empty_user, empty_key
        token = header[7:].strip()

        try:
            key = env["mcp.key"].sudo()._verify(
                token, ip=request.httprequest.remote_addr)
        except NotImplementedError:
            key = empty_key
        if key:
            return key.user_id, key

        oauth_on = env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.oauth_enabled", "True") == "True"
        if oauth_on:
            try:
                tok = env["mcp.oauth.token"].sudo()._verify_access(token)
            except NotImplementedError:
                tok = None
            if tok:
                request._mcp_readonly = (tok.scope or "").strip() == "mcp:read"
                return tok.user_id, empty_key

        return empty_user, empty_key

    @staticmethod
    def _require_auth(principal_user):
        if not principal_user:
            raise jsonrpc.JsonRpcError(
                jsonrpc.SERVER_UNAUTHENTICATED,
                "Provide a valid bearer key or complete the OAuth flow.")

    def _check_origin(self):
        origin = request.httprequest.headers.get("Origin")
        if not origin:
            return None
        host_url = request.httprequest.host_url.rstrip("/")
        if origin.rstrip("/") == host_url:
            return None
        allow = (request.env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.origin_allowlist") or "").split()
        if not allow:
            return None
        return None if origin in allow else "Origin not allowed."

    def _enabled(self):
        return request.env["ir.config_parameter"].sudo().get_param(
            "mcp_server_pyb.enabled", "True") == "True"

    @staticmethod
    def _peek_client_version(requests_):
        for req in requests_:
            if req.method == "initialize" and isinstance(req.params, dict):
                return req.params.get("protocolVersion")
        return None

    def _json(self, payload, status=200):
        return request.make_response(
            json.dumps(payload), status=status,
            headers=[("Content-Type", "application/json")])

    def _cors_preflight(self):
        return request.make_response("", status=204, headers=[
            ("Access-Control-Allow-Origin", request.httprequest.headers.get("Origin", "*")),
            ("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS"),
            ("Access-Control-Allow-Headers", "Authorization, Content-Type, MCP-Protocol-Version"),
            ("Access-Control-Max-Age", "86400"),
        ])
