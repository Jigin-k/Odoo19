/** @odoo-module **/
import {
    Component,
    onMounted,
    onPatched,
    onWillUnmount,
    useState,
    useRef,
} from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";

// ── Helpers ──────────────────────────────────────────────────────────────────
function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    const now = new Date();
    const toDate = (x) => x.toDateString();
    const yest = new Date(now); yest.setDate(yest.getDate() - 1);
    if (toDate(d) === toDate(now))
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (toDate(d) === toDate(yest)) return "Yesterday";
    return d.toLocaleDateString([], { day: "2-digit", month: "2-digit", year: "2-digit" });
}

function formatFull(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return isNaN(d.getTime()) ? "" :
        d.toLocaleString([], { day: "2-digit", month: "short", year: "numeric",
                               hour: "2-digit", minute: "2-digit" });
}

/** Date separator label: Today / Yesterday / "04 Aug 2026" */
function formatDateLabel(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    const now = new Date();
    const yest = new Date(now); yest.setDate(yest.getDate() - 1);
    if (d.toDateString() === now.toDateString())  return "Today";
    if (d.toDateString() === yest.toDateString()) return "Yesterday";
    return d.toLocaleDateString([], { day: "2-digit", month: "short", year: "numeric" });
}

function getInitials(name) {
    return (name || "?").split(/\s+/).filter(Boolean).slice(0, 2)
        .map(w => w[0].toUpperCase()).join("") || "?";
}

function getAvatarColor(name) {
    const p = ["#e17055","#74b9ff","#55efc4","#fdcb6e",
               "#a29bfe","#fd79a8","#00cec9","#6c5ce7",
               "#0984e3","#00b894","#d63031","#e84393"];
    let h = 0;
    for (let i = 0; i < (name || "").length; i++)
        h = name.charCodeAt(i) + ((h << 5) - h);
    return p[Math.abs(h) % p.length];
}

function stateIcon(state, dir) {
    if (dir !== "outbound") return "";
    return { queued: "⏳", sent: "✓", delivered: "✓✓", read: "✓✓", failed: "✗" }[state] || "";
}

// ── Root Component ────────────────────────────────────────────────────────────
class WhatsAppApp extends Component {
    static template = "whatsapp_community.WhatsAppApp";

    setup() {
        this.notification = useService("notification");
        this.busService   = useService("bus_service");

        this.state = useState({
            conversations: [],
            selectedConvId: null,
            currentConv: null,
            messages: [],
            searchQuery: "",
            messageText: "",
            loadingConvs: true,
            loadingMsgs: false,
            sending: false,
            pendingAttachment: null,
        });

        this.msgListRef   = useRef("msgList");
        this.inputRef     = useRef("msgInput");
        this.fileInputRef = useRef("fileInput");
        this._prevMsgCount    = 0;
        this._heartbeatTimer  = null;
        this._pollTimer       = null;
        this._busUnsub        = null;
        this._visibilityFn    = null;

        onMounted(async () => {
            await this._loadConversations();

            // ── Primary: WebSocket bus subscription ───────────────────────────
            // Odoo's busService uses a native WebSocket — messages arrive
            // instantly when the WebSocket worker is active.
            this.busService.addChannel("wacloud_chat_ui");
            this._busUnsub = this.busService.subscribe(
                "wacloud_new_message",
                (payload) => this._onBusMessage(payload)
            );

            // ── Safety net: 3-second silent message poll ────────────────────
            // Runs only when a conversation is open. Fetches only records
            // newer than the last known message id — no flicker because state
            // is updated only when there is actually new data.
            this._pollTimer = setInterval(() => this._msgPoll(), 3000);

            // ── 30-second sidebar heartbeat ──────────────────────────────
            this._heartbeatTimer = setInterval(() => this._sidebarHeartbeat(), 30000);

            // ── Tab visibility catch-up ───────────────────────────────────
            // When the user returns to this tab, do an immediate catch-up.
            this._visibilityFn = () => {
                if (document.visibilityState === "visible") {
                    this._catchUpMessages();
                }
            };
            document.addEventListener("visibilitychange", this._visibilityFn);
        });

        onPatched(() => {
            const el = this.msgListRef.el;
            if (!el) return;
            const n = this.state.messages.length;
            if (n !== this._prevMsgCount) {
                el.scrollTop = el.scrollHeight;
                this._prevMsgCount = n;
            }
        });

        onWillUnmount(() => {
            if (this._pollTimer)      clearInterval(this._pollTimer);
            if (this._heartbeatTimer) clearInterval(this._heartbeatTimer);
            if (this._busUnsub) this._busUnsub();
            if (this._visibilityFn)
                document.removeEventListener("visibilitychange", this._visibilityFn);
        });
    }

    // ── Bus handler ───────────────────────────────────────────────────────────
    _onBusMessage({ conv_id, message, conv_snippet }) {
        // 1) Update conversation snippet in sidebar & bubble to top
        const idx = this.state.conversations.findIndex(c => c.id === conv_id);
        if (idx !== -1) {
            const updated = Object.assign({}, this.state.conversations[idx], conv_snippet);
            const convs = [...this.state.conversations];
            convs.splice(idx, 1);
            convs.unshift(updated);
            this.state.conversations = convs;
        } else {
            // New conversation not yet in the sidebar — reload the list
            this._loadConversations();
        }

        // 2) If this conversation is currently open, append message (deduplicated)
        if (this.state.selectedConvId === conv_id && message) {
            const exists = this.state.messages.some(m => m.id === message.id);
            if (!exists) {
                this.state.messages = [...this.state.messages, message];
            }
        }
    }

    // ── Data loading ──────────────────────────────────────────────────────────
    async _loadConversations() {
        this.state.loadingConvs = true;
        try {
            const result = await rpc("/wacloud/ui/conversations", {});
            this.state.conversations = result || [];
        } catch (_) {}
        finally { this.state.loadingConvs = false; }
    }

    async _loadMessages(convId) {
        this.state.loadingMsgs = true;
        this._prevMsgCount = 0;
        try {
            const res = await rpc("/wacloud/ui/messages", { conv_id: convId });
            if (res && !res.error) {
                this.state.messages    = res.messages || [];
                this.state.currentConv = res.conv     || null;
                this._prevMsgCount = -1;   // force scroll on first load
            }
        } catch (_) {}
        finally { this.state.loadingMsgs = false; }
    }

    /** Silent sidebar-only refresh — runs every 30 s. */
    async _sidebarHeartbeat() {
        try {
            const convs = await rpc("/wacloud/ui/conversations", {});
            if (convs) this.state.conversations = convs;
        } catch (_) {}
    }

    /**
     * Silent 3-second message poll — only runs when a conversation is open.
     * Fetches only messages with id > highest known id, so the query is tiny
     * and state is only updated when there is genuinely new data (no flicker).
     */
    async _msgPoll() {
        if (!this.state.selectedConvId) return;
        try {
            const knownIds = this.state.messages.map(m => m.id);
            const sinceId = knownIds.length ? Math.max(...knownIds) : 0;
            const res = await rpc("/wacloud/ui/messages_since", {
                conv_id: this.state.selectedConvId,
                since_id: sinceId,
            });
            if (res && res.messages && res.messages.length) {
                let changed = false;
                let updated = [...this.state.messages];
                for (const m of res.messages) {
                    const idx = updated.findIndex(e => e.id === m.id);
                    if (idx === -1) {
                        // Genuinely new message
                        updated.push(m);
                        changed = true;
                    } else if (
                        m.attachments && m.attachments.length &&
                        (!updated[idx].attachments || !updated[idx].attachments.length)
                    ) {
                        // Message was already in state with no attachments
                        // (media downloaded after the initial bus event) — update it
                        updated[idx] = m;
                        changed = true;
                    }
                }
                if (changed) this.state.messages = updated;
            }
        } catch (_) {}
    }

    /**
     * Incremental message catch-up — called when the browser tab becomes
     * visible again after being hidden. Fetches only records with id >
     * the highest id we already have, so it's a tiny lightweight query.
     */
    async _catchUpMessages() {
        if (!this.state.selectedConvId) {
            await this._sidebarHeartbeat();
            return;
        }
        try {
            const knownIds = this.state.messages.map(m => m.id);
            const sinceId = knownIds.length ? Math.max(...knownIds) : 0;
            const [convs, res] = await Promise.all([
                rpc("/wacloud/ui/conversations", {}),
                rpc("/wacloud/ui/messages_since", {
                    conv_id: this.state.selectedConvId,
                    since_id: sinceId,
                }),
            ]);
            if (convs) this.state.conversations = convs;
            if (res && res.messages && res.messages.length) {
                let changed = false;
                let updated = [...this.state.messages];
                for (const m of res.messages) {
                    const idx = updated.findIndex(e => e.id === m.id);
                    if (idx === -1) {
                        updated.push(m);
                        changed = true;
                    } else if (
                        m.attachments && m.attachments.length &&
                        (!updated[idx].attachments || !updated[idx].attachments.length)
                    ) {
                        updated[idx] = m;
                        changed = true;
                    }
                }
                if (changed) this.state.messages = updated;
            }
        } catch (_) {}
    }

    // ── User interactions ─────────────────────────────────────────────────────
    async selectConversation(convId) {
        if (this.state.selectedConvId === convId) return;
        this.state.selectedConvId = convId;
        this.state.messages = [];
        await this._loadMessages(convId);
        if (this.inputRef.el) this.inputRef.el.focus();
    }

    triggerFileInput() {
        if (this.fileInputRef && this.fileInputRef.el) {
            this.fileInputRef.el.click();
        }
    }

    onFileSelected(ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = (e) => {
            const result = e.target.result || "";
            const base64Data = result.includes(",") ? result.split(",")[1] : result;
            const isImage = (file.type || "").startsWith("image/");
            this.state.pendingAttachment = {
                name: file.name,
                mimetype: file.type || "application/octet-stream",
                datas: base64Data,
                previewUrl: isImage ? result : null,
            };
        };
        reader.readAsDataURL(file);
        ev.target.value = "";
    }

    clearPendingAttachment() {
        this.state.pendingAttachment = null;
    }

    async sendMessage() {
        const body = (this.state.messageText || "").trim();
        const attachment = this.state.pendingAttachment;
        if ((!body && !attachment) || !this.state.selectedConvId || this.state.sending) return;
        this.state.sending = true;
        try {
            const payload = {
                conv_id: this.state.selectedConvId,
                body,
            };
            if (attachment) {
                payload.attachment = {
                    name: attachment.name,
                    mimetype: attachment.mimetype,
                    datas: attachment.datas,
                };
            }
            const msg = await rpc("/wacloud/ui/send", payload);
            if (msg && !msg.error) {
                const exists = this.state.messages.some(m => m.id === msg.id);
                if (!exists) this.state.messages = [...this.state.messages, msg];
                this.state.messageText = "";
                this.state.pendingAttachment = null;
                this._resetInputHeight();
                this._sidebarHeartbeat();
            } else {
                this.notification.add(`Send failed: ${(msg && msg.error) || "Unknown"}`,
                    { type: "danger" });
            }
        } catch (_) {
            this.notification.add("Failed to send message.", { type: "danger" });
        } finally {
            this.state.sending = false;
        }
    }

    _resetInputHeight() {
        if (this.inputRef.el) {
            this.inputRef.el.style.height = "auto";
        }
    }

    onKeyDown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.sendMessage();
        }
    }

    onSearchInput(ev)  { this.state.searchQuery  = ev.target.value; }

    onMessageInput(ev) {
        this.state.messageText = ev.target.value;
        const el = ev.target;
        el.style.height = "auto";
        el.style.height = Math.min(el.scrollHeight, 120) + "px";
    }

    // ── Computed ──────────────────────────────────────────────────────────────
    get filteredConversations() {
        const q = (this.state.searchQuery || "").toLowerCase().trim();
        if (!q) return this.state.conversations;
        return this.state.conversations.filter(c =>
            (c.partner_name || "").toLowerCase().includes(q) ||
            (c.phone_number || "").includes(q) ||
            (c.account_name || "").toLowerCase().includes(q)
        );
    }

    /** Returns messages annotated with showDate (first msg of each day). */
    get groupedMessages() {
        let lastDate = null;
        return this.state.messages.map(msg => {
            const d = msg.timestamp ? new Date(msg.timestamp).toDateString() : null;
            const showDate = d !== lastDate;
            lastDate = d;
            return { ...msg, showDate };
        });
    }

    // ── Template helpers ──────────────────────────────────────────────────────
    formatTime(iso)        { return formatTime(iso); }
    formatFull(iso)        { return formatFull(iso); }
    formatDateLabel(iso)   { return formatDateLabel(iso); }
    getInitials(name)      { return getInitials(name); }
    getAvatarColor(name)   { return getAvatarColor(name); }
    stateIcon(state, dir)  { return stateIcon(state, dir); }
    isRead(state)          { return state === "read"; }

    isImage(att) {
        if (att && att.is_image) return true;
        const m = ((att && att.mimetype) || "").toLowerCase();
        if (m.startsWith("image/")) return true;
        const name = ((att && att.name) || "").toLowerCase();
        return /\.(jpg|jpeg|png|webp|gif)$/.test(name);
    }

    isVideo(att) {
        if (att && att.is_video) return true;
        const m = ((att && att.mimetype) || "").toLowerCase();
        if (m.startsWith("video/")) return true;
        const name = ((att && att.name) || "").toLowerCase();
        return /\.(mp4|webm|3gp|mov)$/.test(name);
    }

    isAudio(att) {
        if (att && att.is_audio) return true;
        const m = ((att && att.mimetype) || "").toLowerCase();
        if (m.startsWith("audio/")) return true;
        const name = ((att && att.name) || "").toLowerCase();
        return /\.(mp3|ogg|wav|aac|m4a)$/.test(name);
    }

    isGenericBody(body) {
        if (!body) return true;
        const b = body.trim().toLowerCase();
        return (
            !b ||
            b === "[media]" || b === "[image]" || b === "[video]" || b === "[audio]" || b === "[document]" || b === "[message]" ||
            b.includes("📷 image") || b.includes("📄 document") || b.includes("🎥 video") ||
            b.includes("🎵 audio") || b.includes("🎤 voice") || b.includes("🎨 sticker")
        );
    }
}

registry.category("actions").add("wacloud_chat_ui", WhatsAppApp);
