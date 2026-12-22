import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const STORAGE_KEY = "mcp_server_pyb.playground.token";

export class McpPlayground extends Component {
    static template = "mcp_server_pyb.Playground";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this._argsLive = "{}";
        this.state = useState({
            loading: true,
            error: "",
            tools: [],
            selected: null,
            token: storageGet(),
            argsText: "{}",
            running: false,
            response: "",
            responseOk: null,
            client: "claude",
            copied: "",
        });
        onWillStart(async () => {
            try {
                this.state.tools = await this.orm.call("mcp.tool", "js_tool_catalog", [], {
                    surface: "mcp",
                });
            } catch {
                this.state.error = _t("Could not load the tool catalogue.");
            } finally {
                this.state.loading = false;
            }
        });
    }

    get endpoint() {
        return `${window.location.origin}/mcp`;
    }

    get groupedTools() {
        const byCategory = {};
        for (const tool of this.state.tools) {
            const category = (tool._meta && tool._meta.category) || "General";
            (byCategory[category] ??= []).push(tool);
        }
        return Object.keys(byCategory)
            .sort((a, b) => a.localeCompare(b))
            .map((category) => ({
                category,
                tools: byCategory[category].sort((a, b) => a.name.localeCompare(b.name)),
            }));
    }

    pretty(value) {
        return JSON.stringify(value ?? {}, null, 2);
    }

    select(tool) {
        this.state.selected = tool;
        this.state.response = "";
        this.state.responseOk = null;
        this.state.argsText = skeletonFor(tool);
        this._argsLive = this.state.argsText;
    }

    onToken(ev) {
        this.state.token = ev.target.value.trim();
        storageSet(this.state.token);
    }

    onArgs(ev) {
        this._argsLive = ev.target.value;
    }

    onClient(ev) {
        this.state.client = ev.target.value;
    }

    async run() {
        if (!this.state.selected) {
            return;
        }
        let args;
        try {
            args = JSON.parse(this._argsLive || "{}");
        } catch (e) {
            this.state.responseOk = false;
            this.state.response = _t("Arguments are not valid JSON: ") + e.message;
            return;
        }
        this.state.running = true;
        this.state.response = "";
        this.state.responseOk = null;
        try {
            const res = await fetch(this.endpoint, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "MCP-Protocol-Version": "2026-07-28",
                    ...(this.state.token ? { Authorization: `Bearer ${this.state.token}` } : {}),
                },
                body: JSON.stringify({
                    jsonrpc: "2.0",
                    id: Date.now(),
                    method: "tools/call",
                    params: { name: this.state.selected.name, arguments: args },
                }),
            });
            const text = await res.text();
            let pretty = text;
            try {
                pretty = JSON.stringify(JSON.parse(text), null, 2);
            } catch {}
            this.state.responseOk = res.ok && !/"error"\s*:/.test(pretty);
            this.state.response = `HTTP ${res.status}\n\n${pretty}`;
        } catch (e) {
            this.state.responseOk = false;
            this.state.response = _t("Request failed: ") + e.message;
        } finally {
            this.state.running = false;
        }
    }

    get configHint() {
        switch (this.state.client) {
            case "claude":
                return _t(
                    "→ .mcp.json (project) or ~/.claude.json. Or run: " +
                        "claude mcp add --transport http odoo <url> --header \"Authorization: Bearer <token>\"",
                );
            case "cursor":
                return _t("→ .cursor/mcp.json (project) or ~/.cursor/mcp.json");
            case "vscode":
                return _t("→ .vscode/mcp.json — VS Code's key is \"servers\", not \"mcpServers\".");
            case "oauth":
                return _t(
                    "→ Claude.ai / Claude Mobile / ChatGPT ▸ Settings ▸ Connectors ▸ " +
                        "Add custom connector. Paste the URL only — the client runs OAuth itself.",
                );
            default:
                return _t("→ any shell. Swap tools/list for a tools/call body as needed.");
        }
    }

    get configSnippet() {
        const url = this.endpoint;
        const token = this.state.token || "<paste an mcp.key secret or OAuth access token>";
        const headers = { Authorization: `Bearer ${token}` };
        switch (this.state.client) {
            case "claude":
                return JSON.stringify(
                    { mcpServers: { odoo: { type: "http", url, headers } } },
                    null,
                    2,
                );
            case "cursor":
                return JSON.stringify({ mcpServers: { odoo: { url, headers } } }, null, 2);
            case "vscode":
                return JSON.stringify(
                    { servers: { odoo: { type: "http", url, headers } } },
                    null,
                    2,
                );
            case "oauth":
                return [
                    "# Paste this URL as a custom connector - no token, no JSON file.",
                    url,
                    "",
                    "# Claude Code equivalent (runs the OAuth 2.1 flow for you):",
                    `claude mcp add --transport http odoo ${url}`,
                ].join("\n");
            default:
                return [
                    `curl -sS ${url} \\`,
                    `  -H 'Content-Type: application/json' \\`,
                    `  -H 'Authorization: Bearer ${token}' \\`,
                    `  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`,
                ].join("\n");
        }
    }

    async copy(text, tag) {
        try {
            await navigator.clipboard.writeText(text);
            this.state.copied = tag;
            setTimeout(() => (this.state.copied = ""), 1500);
        } catch {}
    }
}

function skeletonFor(tool) {
    const schema = tool.inputSchema || {};
    const props = schema.properties || {};
    const required = new Set(schema.required || []);
    const out = {};
    for (const [name, spec] of Object.entries(props)) {
        if (!required.has(name)) {
            continue;
        }
        out[name] = defaultForType(spec);
    }
    return JSON.stringify(out, null, 2);
}

function defaultForType(spec) {
    if (spec && "default" in spec) {
        return spec.default;
    }
    const t = Array.isArray(spec?.type) ? spec.type[0] : spec?.type;
    switch (t) {
        case "integer":
        case "number":
            return 0;
        case "boolean":
            return false;
        case "array":
            return [];
        case "object":
            return {};
        default:
            return "";
    }
}

function storageGet() {
    try {
        return window.localStorage.getItem(STORAGE_KEY) || "";
    } catch {
        return "";
    }
}

function storageSet(value) {
    try {
        window.localStorage.setItem(STORAGE_KEY, value || "");
    } catch {}
}

registry.category("actions").add("mcp_playground", McpPlayground);
