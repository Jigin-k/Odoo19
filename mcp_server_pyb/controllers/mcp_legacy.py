import logging
import queue
import secrets
import time

from odoo import http
from odoo.http import Response, request

from ..engine import jsonrpc, protocol
from .mcp import McpController

_logger = logging.getLogger(__name__)

_SSE_SESSIONS = {}
_SSE_SESSION_TTL = 3600
_SSE_QUEUE_WAIT = 20
_SSE_QUEUE_MAX = 256

_CORS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Methods", "POST, OPTIONS"),
    ("Access-Control-Allow-Headers", "Authorization, Content-Type, MCP-Protocol-Version"),
    ("Access-Control-Max-Age", "86400"),
]


def _gc_sse_sessions():
    now = time.time()
    for sid, sess in list(_SSE_SESSIONS.items()):
        if now - sess["created"] > _SSE_SESSION_TTL:
            _SSE_SESSIONS.pop(sid, None)


class McpLegacy(http.Controller):

    @http.route("/mcp/health", type="http", auth="none", csrf=False, methods=["GET"])
    def health(self, **kw):
        params = request.env["ir.config_parameter"].sudo()
        return request.make_json_response({
            "status": "ok",
            "server": protocol.SERVER_INFO,
            "protocol_revisions": list(protocol.SUPPORTED_REVISIONS),
            "mcp_enabled": params.get_param("mcp_server_pyb.enabled", "True") == "True",
            "oauth_enabled": params.get_param("mcp_server_pyb.oauth_enabled", "True") == "True",
        })

    @http.route("/mcp/sse", type="http", auth="none", csrf=False, save_session=False,
                readonly=False, methods=["GET"])
    def sse(self, **kw):
        if request.env["ir.config_parameter"].sudo().get_param(
                "mcp_server_pyb.enabled", "True") != "True":
            return request.make_response(
                "event: error\ndata: The MCP endpoint is disabled.\n\n",
                headers=[("Content-Type", "text/event-stream")], status=503)

        principal_user, principal_key = McpController.authenticate_request()
        if not principal_user:
            return request.make_response(
                "event: error\ndata: unauthorized\n\n",
                headers=[("Content-Type", "text/event-stream")], status=401)

        sid = secrets.token_urlsafe(24)
        q = queue.Queue(maxsize=_SSE_QUEUE_MAX)
        _SSE_SESSIONS[sid] = {
            "queue": q,
            "user_id": principal_user.id,
            "key_id": principal_key.id if principal_key else False,
            "created": time.time(),
        }
        _gc_sse_sessions()

        def stream():
            try:
                yield b"retry: 3000\n\n"
                yield f"event: endpoint\ndata: /mcp/messages?session={sid}\n\n".encode()
                while True:
                    try:
                        msg = q.get(timeout=_SSE_QUEUE_WAIT)
                    except queue.Empty:
                        yield b": keep-alive\n\n"
                        continue
                    if msg is None:
                        break
                    yield f"event: message\ndata: {msg}\n\n".encode()
            finally:
                _SSE_SESSIONS.pop(sid, None)

        return Response(stream(), direct_passthrough=True,
                        content_type="text/event-stream; charset=utf-8", headers=[
                            ("Cache-Control", "no-cache"),
                            ("Connection", "keep-alive"),
                            ("X-Accel-Buffering", "no"),
                        ])

    @http.route("/mcp/messages", type="http", auth="none", csrf=False, save_session=False,
                readonly=False, methods=["POST", "OPTIONS"])
    def messages(self, **kw):
        if request.httprequest.method == "OPTIONS":
            return request.make_response("", status=204, headers=_CORS)

        if request.env["ir.config_parameter"].sudo().get_param(
                "mcp_server_pyb.enabled", "True") != "True":
            return request.make_json_response(
                {"error": "The MCP endpoint is disabled."}, status=503, headers=_CORS)

        session_id = request.httprequest.args.get("session") or kw.get("session") or ""
        sess = _SSE_SESSIONS.get(session_id)
        if not sess:
            return request.make_json_response(
                {"error": "Unknown or expired SSE session. Reconnect to /mcp/sse."},
                status=404, headers=_CORS)

        raw = request.httprequest.get_data(as_text=True) or ""
        try:
            parsed, is_batch = jsonrpc.parse(raw)
        except jsonrpc.JsonRpcError as error:
            sess["queue"].put(jsonrpc.serialise(
                [jsonrpc.error_response(None, error)], False))
            return request.make_response("", status=202, headers=_CORS)

        revision = protocol.negotiate(
            request.httprequest.headers.get("MCP-Protocol-Version"),
            McpController._peek_client_version(parsed))

        env = request.env
        user = env["res.users"].sudo().browse(sess["user_id"])
        key = env["mcp.key"].sudo().browse(sess["key_id"]) if sess["key_id"] \
            else env["mcp.key"].sudo().browse()

        ctrl = McpController()
        responses = [ctrl._handle(req, revision, user, key) for req in parsed]
        body = jsonrpc.serialise(responses, is_batch)
        if body:
            try:
                sess["queue"].put_nowait(body)
            except queue.Full:
                return request.make_json_response(
                    {"error": "SSE stream backpressure; reconnect."},
                    status=503, headers=_CORS)
        return request.make_response("", status=202, headers=_CORS)
