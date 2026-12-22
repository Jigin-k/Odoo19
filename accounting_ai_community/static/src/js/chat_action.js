/** @odoo-module **/
/**
 * AI Accounting — Ask Your Books Chat Client Action
 * Registers the OWL component that provides the full chat UI.
 */

import { Component, useState, useRef, onMounted, onWillStart, markup } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";

// ---------------------------------------------------------------------------
// Markdown renderer (lightweight — no external dependency)
// ---------------------------------------------------------------------------

/**
 * Convert simple markdown to HTML.
 * Supports: **bold**, *italic*, `code`, tables, bullet lists, headings.
 */
function renderMarkdown(text) {
    if (!text) return markup("");
    let html = text.trim();
    if (!html.startsWith("<")) {
        html = html
            // Escape HTML
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            // Headings
            .replace(/^### (.+)$/gm, "<h3>$1</h3>")
            .replace(/^## (.+)$/gm, "<h2>$1</h2>")
            .replace(/^# (.+)$/gm, "<h1>$1</h1>")
            // Bold / italic / code
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/\*(.+?)\*/g, "<em>$1</em>")
            .replace(/`(.+?)`/g, "<code>$1</code>")
            // Bullet lists
            .replace(/^[\-\*] (.+)$/gm, "<li>$1</li>")
            // Paragraphs
            .replace(/\n\n/g, "</p><p>");

        // Wrap consecutive <li> in <ul>
        html = html.replace(/(<li>.*?<\/li>(\n|$))+/gs, (m) => `<ul>${m}</ul>`);

        // Simple table: | col | col |
        html = html.replace(/(\|.+\|\n?)+/g, (tableBlock) => {
            const rows = tableBlock.trim().split("\n").map((r) => r.trim());
            let tableHtml = '<table class="table table-sm table-bordered">';
            rows.forEach((row, idx) => {
                if (/^\|[-\s|]+\|$/.test(row)) return; // separator row
                const cells = row.replace(/^\||\|$/g, "").split("|");
                const tag = idx === 0 ? "th" : "td";
                tableHtml += "<tr>" + cells.map((c) => `<${tag}>${c.trim()}</${tag}>`).join("") + "</tr>";
            });
            tableHtml += "</table>";
            return tableHtml;
        });

        html = `<p>${html}</p>`;
    }
    return markup(html);
}

// ---------------------------------------------------------------------------
// Chat Action Component
// ---------------------------------------------------------------------------

class ChatAction extends Component {
    static template = "accounting_ai.ChatAction";
    static props = ["*"];

    setup() {
        this.notification = useService("notification");

        this.state = useState({
            sessions: [],
            activeSessionId: null,
            messages: [],
            inputText: "",
            loading: false,
            sessionLoading: true,
        });

        this.inputRef = useRef("chatInput");
        this.messagesRef = useRef("messagesContainer");

        onWillStart(async () => {
            await this._loadSessions();
        });

        onMounted(() => {
            this._scrollToBottom();
        });
    }

    // -----------------------------------------------------------------------
    // Data loading
    // -----------------------------------------------------------------------

    async _loadSessions() {
        try {
            const sessions = await rpc("/accounting_ai/chat/sessions", {});
            this.state.sessions = sessions || [];
            if (sessions && sessions.length > 0) {
                await this._selectSession(sessions[0].id);
            }
        } catch (e) {
            this.notification.add("Could not load chat sessions.", { type: "warning" });
        } finally {
            this.state.sessionLoading = false;
        }
    }

    async _selectSession(sessionId) {
        this.state.activeSessionId = sessionId;
        this.state.messages = [];
        try {
            const msgs = await rpc("/accounting_ai/chat/session_messages", {
                session_id: sessionId,
            });
            this.state.messages = msgs || [];
        } catch (e) {
            this.notification.add("Could not load messages.", { type: "warning" });
        }
        this._scrollToBottom();
    }

    // -----------------------------------------------------------------------
    // Actions
    // -----------------------------------------------------------------------

    async onNewSession() {
        try {
            const result = await rpc("/accounting_ai/chat/new_session", {});
            const newSession = { id: result.session_id, name: result.name, message_count: 0 };
            this.state.sessions = [newSession, ...this.state.sessions];
            await this._selectSession(result.session_id);
        } catch (e) {
            this.notification.add("Failed to create new session.", { type: "danger" });
        }
    }

    async onSelectSession(sessionId) {
        if (sessionId === this.state.activeSessionId) return;
        await this._selectSession(sessionId);
    }

    async onArchiveSession(ev, sessionId) {
        ev.stopPropagation();
        try {
            await rpc("/accounting_ai/chat/archive_session", { session_id: sessionId });
            this.state.sessions = this.state.sessions.filter((s) => s.id !== sessionId);
            if (this.state.activeSessionId === sessionId) {
                this.state.activeSessionId = null;
                this.state.messages = [];
                if (this.state.sessions.length > 0) {
                    await this._selectSession(this.state.sessions[0].id);
                }
            }
        } catch (e) {
            this.notification.add("Failed to archive session.", { type: "danger" });
        }
    }

    async onSend() {
        const question = (this.state.inputText || "").trim();
        if (!question || this.state.loading) return;

        // Optimistic: add user message immediately
        this.state.messages = [
            ...this.state.messages,
            { role: "user", content: question, tool_calls: [] },
        ];
        this.state.inputText = "";
        this.state.loading = true;
        this._scrollToBottom();

        try {
            const result = await rpc("/accounting_ai/chat/ask", {
                session_id: this.state.activeSessionId,
                question,
            });

            if (result.error) {
                this.notification.add(result.error, { type: "danger" });
                return;
            }

            // Update session ID if newly created
            if (!this.state.activeSessionId && result.session_id) {
                this.state.activeSessionId = result.session_id;
                await this._loadSessions();
            }

            this.state.messages = [
                ...this.state.messages,
                {
                    role: "assistant",
                    content: result.answer || "",
                    tool_calls: result.tool_calls || [],
                },
            ];

            // Update session name in sidebar
            const sess = this.state.sessions.find(
                (s) => s.id === this.state.activeSessionId
            );
            if (sess) sess.message_count += 2;

        } catch (e) {
            this.notification.add("Failed to get AI response. Please try again.", {
                type: "danger",
            });
        } finally {
            this.state.loading = false;
            this._scrollToBottom();
        }
    }

    onKeyDown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.onSend();
        }
    }

    // -----------------------------------------------------------------------
    // Helpers
    // -----------------------------------------------------------------------

    _scrollToBottom() {
        setTimeout(() => {
            const el = this.messagesRef.el;
            if (el) el.scrollTop = el.scrollHeight;
        }, 50);
    }

    renderMarkdown(text) {
        return renderMarkdown(text);
    }

    formatArgs(args) {
        if (!args) return "";
        try {
            return typeof args === "string" ? args : JSON.stringify(args);
        } catch (e) {
            return String(args);
        }
    }

    getActiveSessionName() {
        const sess = this.state.sessions.find(
            (s) => s.id === this.state.activeSessionId
        );
        return sess ? sess.name : "Ask Your Books";
    }
}

registry.category("actions").add("accounting_ai.ChatAction", ChatAction);
