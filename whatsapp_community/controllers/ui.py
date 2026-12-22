# -*- coding: utf-8 -*-
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class WaCloudUI(http.Controller):
    """JSON endpoints consumed exclusively by the WhatsApp Desktop UI
    OWL client action. All routes require an authenticated Odoo session."""

    # ------------------------------------------------------------------
    # Conversations list (sidebar)
    # ------------------------------------------------------------------
    @http.route("/wacloud/ui/conversations", type="jsonrpc", auth="user",
                methods=["POST"], csrf=False)
    def conversations(self):
        """Return all conversations the current user can access, ordered by
        most-recent inbound message. Includes the last message snippet so the
        sidebar card can show a preview without a second RPC call."""
        env = request.env
        convs = env["wacloud.conversation"].search(
            [("account_id", "!=", False)],
            order="last_inbound_at desc nulls last, id desc",
        )
        WaMsg = env["wacloud.message"]
        result = []
        for conv in convs:
            last_msg = WaMsg.search(
                [("phone_number", "=", conv.phone_number),
                 ("account_id", "=", conv.account_id.id)],
                limit=1, order="timestamp desc, id desc"
            )
            result.append({
                "id": conv.id,
                "phone_number": conv.phone_number,
                "partner_name": conv.partner_id.name or conv.phone_number,
                "partner_id": conv.partner_id.id or False,
                "account_id": conv.account_id.id,
                "account_name": conv.account_id.name or "",
                "display_phone": conv.account_id.display_phone_number or "",
                "is_window_open": conv.is_window_open,
                "message_count": conv.message_count,
                "last_inbound_at": (
                    conv.last_inbound_at.isoformat() if conv.last_inbound_at else False
                ),
                "last_message_body": last_msg.body or "" if last_msg else "",
                "last_message_timestamp": (
                    last_msg.timestamp.isoformat()
                    if last_msg and last_msg.timestamp else False
                ),
                "last_message_direction": last_msg.direction if last_msg else False,
                "last_message_state": last_msg.state if last_msg else False,
            })
        return result

    # ------------------------------------------------------------------
    # Message history for one conversation
    # ------------------------------------------------------------------
    @http.route("/wacloud/ui/messages", type="jsonrpc", auth="user",
                methods=["POST"], csrf=False)
    def messages(self, conv_id, offset=0, limit=80):
        """Return messages for `conv_id`, oldest-first (chronological order
        so chat bubbles render top → bottom naturally)."""
        conv = request.env["wacloud.conversation"].sudo().browse(int(conv_id))
        if not conv.exists():
            return {"error": "conversation_not_found", "messages": []}

        msgs = request.env["wacloud.message"].sudo().search(
            [("phone_number", "=", conv.phone_number),
             ("account_id", "=", conv.account_id.id)],
            order="timestamp asc, id asc",
            offset=int(offset),
        )
        result = []
        for m in msgs:
            attachments = []
            for att in m.sudo().attachment_ids:
                mtype = att.mimetype or ""
                fname = (att.name or "").lower()
                if not mtype or mtype == "application/octet-stream":
                    if fname.endswith(('.jpg', '.jpeg', '.png', '.webp', '.gif')):
                        mtype = "image/" + fname.split('.')[-1].replace('jpg', 'jpeg')
                    elif fname.endswith(('.mp4', '.webm', '.3gp', '.mov')):
                        mtype = "video/" + fname.split('.')[-1]
                    elif fname.endswith(('.mp3', '.ogg', '.wav', '.aac', '.m4a')):
                        mtype = "audio/" + fname.split('.')[-1]
                attachments.append({
                    "id": att.id,
                    "name": att.name,
                    "mimetype": mtype,
                    "url": f"/web/content/{att.id}?download=true",
                    "raw_url": f"/web/content/{att.id}",
                    "is_image": mtype.startswith("image/"),
                    "is_video": mtype.startswith("video/"),
                    "is_audio": mtype.startswith("audio/"),
                })
            result.append({
                "id": m.id,
                "direction": m.direction,
                "body": m.body or "",
                "message_type": m.message_type,
                "state": m.state,
                "timestamp": m.timestamp.isoformat() if m.timestamp else False,
                "partner_name": m.partner_id.name or m.phone_number or "",
                "failure_reason": m.failure_reason or "",
                "attachments": attachments,
            })
        return {"messages": result, "conv": {
            "id": conv.id,
            "phone_number": conv.phone_number,
            "partner_name": conv.partner_id.name or conv.phone_number,
            "is_window_open": conv.is_window_open,
            "account_name": conv.account_id.name,
        }}

    # ------------------------------------------------------------------
    # Incremental message fetch: only messages newer than since_id
    # Used by the 5-second frontend poll for real-time inbound delivery
    # ------------------------------------------------------------------
    @http.route("/wacloud/ui/messages_since", type="jsonrpc", auth="user",
                methods=["POST"], csrf=False)
    def messages_since(self, conv_id, since_id=0):
        """Return messages newer than `since_id` for the given conversation.
        This is called every 5 s by the UI as a lightweight safety net in case
        a bus event was missed. Returns only the delta, not the full history."""
        conv = request.env["wacloud.conversation"].sudo().browse(int(conv_id))
        if not conv.exists():
            return {"messages": []}

        domain = [
            ("phone_number", "=", conv.phone_number),
            ("account_id", "=", conv.account_id.id),
        ]
        if since_id:
            domain.append(("id", ">", int(since_id)))

        msgs = request.env["wacloud.message"].sudo().search(
            domain, order="id asc", limit=50
        )
        result = []
        for m in msgs:
            attachments = []
            for att in m.sudo().attachment_ids:
                mtype = att.mimetype or ""
                fname = (att.name or "").lower()
                if not mtype or mtype == "application/octet-stream":
                    if fname.endswith(('.jpg', '.jpeg', '.png', '.webp', '.gif')):
                        mtype = "image/" + fname.split('.')[-1].replace('jpg', 'jpeg')
                    elif fname.endswith(('.mp4', '.webm', '.3gp', '.mov')):
                        mtype = "video/" + fname.split('.')[-1]
                    elif fname.endswith(('.mp3', '.ogg', '.wav', '.aac', '.m4a')):
                        mtype = "audio/" + fname.split('.')[-1]
                attachments.append({
                    "id": att.id,
                    "name": att.name,
                    "mimetype": mtype,
                    "url": f"/web/content/{att.id}?download=true",
                    "raw_url": f"/web/content/{att.id}",
                    "is_image": mtype.startswith("image/"),
                    "is_video": mtype.startswith("video/"),
                    "is_audio": mtype.startswith("audio/"),
                })
            result.append({
                "id": m.id,
                "direction": m.direction,
                "body": m.body or "",
                "message_type": m.message_type,
                "state": m.state,
                "timestamp": m.timestamp.isoformat() if m.timestamp else False,
                "partner_name": m.partner_id.name or m.phone_number or "",
                "failure_reason": m.failure_reason or "",
                "attachments": attachments,
            })
        return {"messages": result}

    # ------------------------------------------------------------------
    # Send a new outbound text message
    # ------------------------------------------------------------------
    @http.route("/wacloud/ui/send", type="jsonrpc", auth="user",
                methods=["POST"], csrf=False)
    def send(self, conv_id, body="", attachment=None):
        """Send an outbound text/media message for the given conversation."""
        body = (body or "").strip()
        conv = request.env["wacloud.conversation"].browse(int(conv_id))
        if not conv.exists():
            return {"error": "conversation_not_found"}

        attachment_records = request.env["ir.attachment"]
        if attachment and isinstance(attachment, dict) and attachment.get("datas"):
            att_val = {
                "name": attachment.get("name") or "file",
                "datas": attachment.get("datas"),
                "mimetype": attachment.get("mimetype") or "application/octet-stream",
            }
            attachment_records = request.env["ir.attachment"].create(att_val)

        if not body and not attachment_records:
            return {"error": "empty_body"}

        account = conv.account_id
        partner = conv.partner_id
        number = conv.phone_number
        try:
            msg = request.env["wacloud.message"].sudo()._send_outbound(
                account, partner, number, body=body, attachments=attachment_records
            )
        except Exception as exc:
            _logger.exception("wacloud UI: send failed conv=%s", conv_id)
            return {"error": str(exc)}

        att_list = []
        for att in msg.attachment_ids:
            mtype = att.mimetype or ""
            fname = (att.name or "").lower()
            if not mtype or mtype == "application/octet-stream":
                if fname.endswith(('.jpg', '.jpeg', '.png', '.webp', '.gif')):
                    mtype = "image/" + fname.split('.')[-1].replace('jpg', 'jpeg')
                elif fname.endswith(('.mp4', '.webm', '.3gp', '.mov')):
                    mtype = "video/" + fname.split('.')[-1]
                elif fname.endswith(('.mp3', '.ogg', '.wav', '.aac', '.m4a')):
                    mtype = "audio/" + fname.split('.')[-1]
            att_list.append({
                "id": att.id,
                "name": att.name,
                "mimetype": mtype,
                "url": f"/web/content/{att.id}?download=true",
                "raw_url": f"/web/content/{att.id}",
                "is_image": mtype.startswith("image/"),
                "is_video": mtype.startswith("video/"),
                "is_audio": mtype.startswith("audio/"),
            })

        return {
            "id": msg.id,
            "direction": msg.direction,
            "body": msg.body or "",
            "message_type": msg.message_type,
            "state": msg.state,
            "timestamp": msg.timestamp.isoformat() if msg.timestamp else False,
            "partner_name": partner.name or number or "",
            "failure_reason": msg.failure_reason or "",
            "attachments": att_list,
        }
