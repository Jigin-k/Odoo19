
REVISION_STATELESS = "2026-07-28"
REVISION_SESSIONED = "2025-11-25"
REVISION_LEGACY_SSE = "2025-06-18"

SUPPORTED_REVISIONS = (REVISION_STATELESS, REVISION_SESSIONED, REVISION_LEGACY_SSE)
DEFAULT_REVISION = REVISION_STATELESS

SESSIONED_REVISIONS = frozenset({REVISION_SESSIONED, REVISION_LEGACY_SSE})

SERVER_INFO = {
    "name": "odoo-mcp-server-pyb",
    "title": "Odoo MCP Server (PyBeans)",
    "version": "19.0.1.0.0",
}


def negotiate(header_value, client_advertised=None):
    for candidate in (header_value, client_advertised):
        if candidate and candidate in SUPPORTED_REVISIONS:
            return candidate
    return DEFAULT_REVISION


def is_sessioned(revision):
    return revision in SESSIONED_REVISIONS


def initialize_result(revision, capabilities=None, instructions=None):
    result = {
        "protocolVersion": revision,
        "serverInfo": dict(SERVER_INFO),
        "capabilities": capabilities or default_capabilities(revision),
    }
    if instructions:
        result["instructions"] = instructions
    return result


def default_capabilities(revision):
    caps = {
        "tools": {"listChanged": True},
        "resources": {"listChanged": True, "subscribe": False},
        "prompts": {"listChanged": True},
    }
    if revision == REVISION_STATELESS:
        caps["tasks"] = {"list": True, "cancel": True}
    return caps


def shape_tool_call_result(revision, payload, task_handle=None):
    if revision == REVISION_STATELESS and task_handle:
        return {"task": task_handle}
    return payload
