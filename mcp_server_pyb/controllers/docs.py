import logging
import os

from odoo import http
from odoo.http import request
from odoo.modules.module import get_module_path

from ..engine import markdown_lite

_logger = logging.getLogger(__name__)

DOC_MANUALS = (
    ("mcp_server_pyb", "user_manual", "MCP Server — user manual"),
    ("ai_suite_pyb", "user_manual", "AI Copilot & Studio — combined manual"),
)


def manual_catalogue(env):
    Module = env["ir.module.module"]
    entries = []
    for module, key, title in DOC_MANUALS:
        if not Module._pyb_installed(module):
            continue
        base = get_module_path(module, display_warning=False)
        if not base:
            continue
        path = os.path.join(base, "doc", "%s.md" % key)
        if not os.path.isfile(path):
            continue
        entries.append({
            "module": module,
            "key": key,
            "title": title,
            "path": path,
        })
    return entries


def lookup_manual(env, module, key):
    for entry in manual_catalogue(env):
        if entry["module"] == module and entry["key"] == key:
            return entry
    return None


def read_manual(entry):
    try:
        with open(entry["path"], "r", encoding="utf-8") as handle:
            source = handle.read()
    except OSError:
        _logger.exception("Could not read documentation file %s", entry["path"])
        return None
    return markdown_lite.render(source)


def require_internal():
    user = request.env.user
    if not user or user._is_public() or not user._is_internal():
        raise request.not_found()


class McpDocsController(http.Controller):

    HOME_MODULE = "mcp_server_pyb"

    @http.route("/mcp/docs", type="http", auth="user", website=False, sitemap=False)
    def index(self, **kw):
        require_internal()
        entries = manual_catalogue(request.env)
        home = next((e for e in entries if e["module"] == self.HOME_MODULE), None)
        target = home or (entries[0] if entries else None)
        if target:
            return request.redirect(
                "/mcp/docs/%s/%s" % (target["module"], target["key"]))
        return request.render("mcp_server_pyb.docs_page", {
            "entries": [], "current": None, "body": "", "headings": [],
        })

    @http.route("/mcp/docs/<string:module>/<string:key>", type="http", auth="user",
                website=False, sitemap=False)
    def page(self, module, key, **kw):
        require_internal()
        entry = lookup_manual(request.env, module, key)
        if not entry:
            raise request.not_found()
        rendered = read_manual(entry)
        if rendered is None:
            raise request.not_found()
        body, headings = rendered
        return request.render("mcp_server_pyb.docs_page", {
            "entries": manual_catalogue(request.env),
            "current": entry,
            "body": body,
            "headings": headings,
        })
