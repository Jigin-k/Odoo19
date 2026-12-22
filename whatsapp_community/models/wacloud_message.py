# -*- coding: utf-8 -*-
import base64
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..lib.cloud_api import WaCloudError

_logger = logging.getLogger(__name__)

MEDIA_TYPES = ("image", "document", "video", "audio", "voice", "sticker")


class WaCloudMessage(models.Model):
    _name = "wacloud.message"
    _description = "WhatsApp Message"
    _rec_name = "wa_message_id"
    _order = "timestamp desc, id desc"

    account_id = fields.Many2one("wacloud.account", required=True, index=True)
    company_id = fields.Many2one(related="account_id.company_id", store=True, index=True)
    direction = fields.Selection([("inbound", "Inbound"), ("outbound", "Outbound")],
                                  required=True)
    wa_message_id = fields.Char("Meta Message ID", index=True, copy=False)
    partner_id = fields.Many2one("res.partner", index=True)
    phone_number = fields.Char()
    message_type = fields.Selection([
        ("text", "Text"), ("image", "Image"), ("document", "Document"),
        ("video", "Video"), ("audio", "Audio"), ("voice", "Voice"),
        ("template", "Template"), ("interactive", "Interactive"),
        ("location", "Location"), ("contacts", "Contacts"),
        ("button", "Button"), ("reaction", "Reaction"), ("sticker", "Sticker"),
    ], default="text")
    body = fields.Text()
    attachment_ids = fields.Many2many("ir.attachment")
    template_id = fields.Many2one("wacloud.template")
    mail_message_id = fields.Many2one("mail.message")
    channel_id = fields.Many2one("discuss.channel")
    res_model = fields.Char(index=True)
    res_id = fields.Integer(index=True)
    state = fields.Selection([
        ("queued", "Queued"), ("sent", "Sent"), ("delivered", "Delivered"),
        ("read", "Read"), ("failed", "Failed"), ("received", "Received"),
    ], default="queued", index=True)
    failure_type = fields.Char()
    failure_reason = fields.Char()
    retry_count = fields.Integer(default=0)
    timestamp = fields.Datetime(default=fields.Datetime.now)

    @api.model
    def _get_whatsapp_media_type(self, mimetype):
        if not mimetype:
            return "document"
        mimetype = mimetype.lower()
        if mimetype.startswith("image/"):
            return "image"
        elif mimetype.startswith("video/"):
            return "video"
        elif mimetype.startswith("audio/"):
            return "audio"
        return "document"

    # -- outbound ----------------------------------------------------------
    @api.model
    def _send_outbound(self, account, partner, number, *, body=None, template=None,
                        record=None, attachments=None, post_to_channel=True):
        client = account._get_client()
        mtype = "text"
        clean_body = body or ""
        try:
            if template:
                comps = template._render_components(record) if record else []
                res = client.send_template(number, template.template_name,
                                            template.lang_code, comps)
                mtype = "template"
                if attachments:
                    try:
                        att = attachments[0]
                        file_bytes = att.raw or (base64.b64decode(att.datas) if att.datas else b"")
                        mtype_media = self._get_whatsapp_media_type(att.mimetype)
                        media = client.upload_media(file_bytes, att.mimetype or "application/octet-stream", att.name or "file")
                        filename_param = att.name if mtype_media == "document" else None
                        client.send_media(number, mtype_media, media_id=media.get("id"),
                                          filename=filename_param)
                    except Exception as exc:
                        _logger.warning("Failed to send attachment alongside template: %s", exc)
            elif attachments:
                att = attachments[0]
                file_bytes = att.raw or (base64.b64decode(att.datas) if att.datas else b"")
                mtype = self._get_whatsapp_media_type(att.mimetype)
                media = client.upload_media(file_bytes, att.mimetype or "application/octet-stream", att.name or "file")
                filename_param = att.name if mtype == "document" else None
                res = client.send_media(number, mtype, media_id=media.get("id"),
                                         filename=filename_param, caption=clean_body or None)
            else:
                res = client.send_text(number, clean_body)
                mtype = "text"
            wamid = (res.get("messages") or [{}])[0].get("id")
            state, failure_type, failure_reason = "sent", False, False
        except WaCloudError as exc:
            wamid, state = False, "failed"
            failure_type, failure_reason = str(exc.code or ""), str(exc)

        conv = self.env["wacloud.conversation"].sudo()._get_or_create(account, partner, number)
        msg = self.create({
            "account_id": account.id, "direction": "outbound",
            "partner_id": partner.id if partner else False, "phone_number": number,
            "wa_message_id": wamid,
            "message_type": mtype, "body": clean_body or (template.body_text if template else ""),
            "template_id": template.id if template else False,
            "attachment_ids": [(6, 0, [a.id for a in (attachments or [])])],
            "res_model": record._name if record else False,
            "res_id": record.id if record else False,
            "state": state,
            "failure_type": failure_type,
            "failure_reason": failure_reason,
            "channel_id": conv.channel_id.id if conv.channel_id else False,
        })
        if post_to_channel and conv.channel_id:
            channel_body = msg.body or (f"[{mtype}]" if mtype != "text" else "[message]")
            conv.channel_id.message_post(
                body=channel_body, message_type="notification",
                subtype_xmlid="mail.mt_note",
                attachment_ids=msg.attachment_ids.ids)
        msg._notify_bus(conv)
        return msg

    # -- real-time bus notification ----------------------------------------
    def _notify_bus(self, conv):
        """Push a real-time notification to all active UI clients so the
        WhatsApp Desktop UI updates instantly without waiting for a poll."""
        self.ensure_one()
        try:
            attachments = []
            for att in self.attachment_ids:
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
            payload = {
                'conv_id': conv.id,
                'message': {
                    'id': self.id,
                    'direction': self.direction,
                    'body': self.body or '',
                    'message_type': self.message_type,
                    'state': self.state,
                    'timestamp': self.timestamp.isoformat() if self.timestamp else False,
                    'partner_name': self.partner_id.name or self.phone_number or '',
                    'failure_reason': self.failure_reason or '',
                    'attachments': attachments,
                },
                'conv_snippet': {
                    'id': conv.id,
                    'last_message_body': self.body or (f"[{self.message_type}]" if self.message_type != "text" else ""),
                    'last_message_timestamp': (
                        self.timestamp.isoformat() if self.timestamp else False
                    ),
                    'last_message_direction': self.direction,
                    'last_message_state': self.state,
                },
            }
            self.env['bus.bus']._sendone('wacloud_chat_ui', 'wacloud_new_message', payload)
        except Exception:
            _logger.warning('wacloud: bus notification failed for msg %s', self.id,
                            exc_info=True)

    def _attempt_resend(self):
        """Retry sending this outbound message via the Cloud API, updating
        its state/retry_count in place. Shared by the manual Resend button
        and the retry cron."""
        self.ensure_one()
        client = self.account_id._get_client()
        try:
            if self.template_id:
                record = (self.env[self.res_model].browse(self.res_id)
                          if self.res_model and self.res_id else None)
                comps = self.template_id._render_components(record) if record else []
                res = client.send_template(self.phone_number, self.template_id.template_name,
                                            self.template_id.lang_code, comps)
            elif self.attachment_ids:
                att = self.attachment_ids[0]
                file_bytes = att.raw or (base64.b64decode(att.datas) if att.datas else b"")
                mtype = self._get_whatsapp_media_type(att.mimetype)
                media = client.upload_media(file_bytes, att.mimetype or "application/octet-stream", att.name or "file")
                filename_param = att.name if mtype == "document" else None
                res = client.send_media(self.phone_number, mtype, media_id=media.get("id"),
                                         filename=filename_param, caption=self.body or None)
            else:
                res = client.send_text(self.phone_number, self.body or "")
            self.write({
                "wa_message_id": (res.get("messages") or [{}])[0].get("id"),
                "state": "sent", "retry_count": self.retry_count + 1,
                "failure_type": False, "failure_reason": False,
            })
        except WaCloudError as exc:
            self.write({
                "retry_count": self.retry_count + 1,
                "state": "failed",
                "failure_type": str(exc.code or ""),
                "failure_reason": str(exc),
            })

    def action_resend(self):
        """Manual resend, exposed as a button on failed/queued messages."""
        for msg in self:
            if msg.direction != "outbound" or msg.state not in ("failed", "queued"):
                raise UserError(self.env._("Only failed or queued outbound messages can be resent."))
            msg._attempt_resend()

    @api.model
    def _cron_retry_failed(self, max_retries=3):
        messages = self.search([
            ("state", "in", ("failed", "queued")),
            ("direction", "=", "outbound"),
            ("retry_count", "<", max_retries),
        ])
        for msg in messages:
            msg._attempt_resend()

    # -- inbound -------------------------------------------------------------
    @api.model
    def _store_inbound(self, account, partner, msg, channel=None):
        mtype = msg.get("type", "text")
        body = self._extract_body(msg, mtype)
        rec = self.create({
            "account_id": account.id, "direction": "inbound",
            "partner_id": partner.id if partner else False,
            "phone_number": msg.get("from"), "wa_message_id": msg.get("id"),
            "message_type": mtype if mtype in dict(self._fields["message_type"].selection) else "text",
            "body": body, "state": "received",
            "channel_id": channel.id if channel else account.channel_id.id,
        })
        if mtype in MEDIA_TYPES:
            media_id = (msg.get(mtype) or {}).get("id")
            if media_id:
                rec._download_media(account, media_id, mtype)
        return rec

    def _extract_body(self, msg, mtype):
        if mtype == "text":
            return (msg.get("text") or {}).get("body", "")
        if mtype == "interactive":
            interactive = msg.get("interactive") or {}
            reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
            return reply.get("title") or reply.get("id") or ""
        if mtype == "button":
            return (msg.get("button") or {}).get("text", "")
        if mtype == "location":
            loc = msg.get("location") or {}
            return loc.get("name") or f"{loc.get('latitude')}, {loc.get('longitude')}"
        if mtype == "contacts":
            names = [(c.get("name") or {}).get("formatted_name", "")
                     for c in msg.get("contacts") or []]
            return ", ".join(filter(None, names))
        if mtype == "reaction":
            return (msg.get("reaction") or {}).get("emoji", "")
        if mtype in MEDIA_TYPES:
            caption = (msg.get(mtype) or {}).get("caption", "")
            if caption:
                return caption
            labels = {
                "image": "📷 Image",
                "document": "📄 Document",
                "video": "🎥 Video",
                "audio": "🎵 Audio",
                "voice": "🎤 Voice Message",
                "sticker": "🎨 Sticker",
            }
            return labels.get(mtype, "[Media]")
        return ""

    def _download_media(self, account, media_id, mtype):
        self.ensure_one()
        param_val = self.env["ir.config_parameter"].sudo().get_param("wacloud.log_content")
        # In Odoo, Boolean config_parameters store "True" or "False" strings.
        # Default to True (enabled) if not set.
        if param_val is not False and param_val is not None:
            if str(param_val).lower() not in ("true", "1"):
                _logger.info("wacloud: media download skipped because wacloud.log_content is disabled")
                return
        _logger.info("wacloud: downloading media %s type=%s for msg %s", media_id, mtype, self.id)
        try:
            client = account._get_client()
            media_info = client.get_media_url(media_id)
            url = media_info.get("url")
            if not url:
                _logger.warning("wacloud: no download URL returned for media %s", media_id)
                return
            mime = media_info.get("mime_type") or ""
            content = client.download_media(url)
            ext_map = {
                "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
                "video/mp4": ".mp4", "video/3gpp": ".3gp", "video/webm": ".webm",
                "audio/aac": ".aac", "audio/mp4": ".m4a", "audio/mpeg": ".mp3", "audio/ogg": ".ogg", "audio/wav": ".wav",
                "application/pdf": ".pdf",
            }
            ext = ext_map.get(mime, "")
            filename = f"whatsapp_{media_id}{ext}"
            att = self.env["ir.attachment"].sudo().create({
                "name": filename,
                "mimetype": mime or "application/octet-stream",
                "raw": content,
                "res_model": self._name,
                "res_id": self.id,
            })
            self.sudo().write({"attachment_ids": [(4, att.id)]})
            # Invalidate so _notify_bus (called after this) reads fresh
            # attachment_ids including the just-downloaded image.
            self.invalidate_recordset(["attachment_ids"])
            _logger.info("wacloud: successfully downloaded and attached media %s (att id %s)", media_id, att.id)
        except Exception:
            _logger.warning("wacloud: failed to download media %s", media_id, exc_info=True)

    def _apply_status(self, status):
        state = status.get("status")
        vals = {}
        if state in dict(self._fields["state"].selection):
            vals["state"] = state
        if state == "failed":
            err = (status.get("errors") or [{}])[0]
            vals.update(failure_type=str(err.get("code") or ""), failure_reason=err.get("title"))
        if vals:
            self.write(vals)

    def _post_to_inbox(self):
        """Post inbound message into the account's Discuss channel (live via mail bus)."""
        for m in self.sudo().filtered("channel_id"):
            mm = m.channel_id.sudo().message_post(
                body=m.body or "[media]", author_id=m.partner_id.id or False,
                message_type="comment", subtype_xmlid="mail.mt_comment",
                attachment_ids=m.sudo().attachment_ids.ids)
            m.sudo().mail_message_id = mm.id

    @api.model
    def _backfill_conversation_channels(self):
        """One-time migration: messages sent/received before per-contact
        Discuss channels existed have no channel_id (outbound) or point at
        the old shared account channel (inbound). Re-group them into each
        contact's own conversation channel, in chronological order, so
        historical threads look the same as new ones. Idempotent — already
        backfilled messages (mail_message_id set) are skipped, safe to
        run more than once."""
        Conversation = self.env["wacloud.conversation"].sudo()
        pairs = self.sudo()._read_group(
            [("phone_number", "!=", False)],
            ["account_id", "phone_number"],
        )
        for account, number in pairs:
            if not account:
                continue
            with_partner = self.sudo().search([
                ("account_id", "=", account.id), ("phone_number", "=", number),
                ("partner_id", "!=", False)], limit=1)
            conv = Conversation._get_or_create(account, with_partner.partner_id, number)
            if not conv.channel_id:
                continue
            messages = self.sudo().search([
                ("account_id", "=", account.id), ("phone_number", "=", number),
                ("mail_message_id", "=", False),
            ], order="timestamp asc")
            for m in messages:
                if m.direction == "inbound":
                    mm = conv.channel_id.message_post(
                        body=m.body or "[media]", author_id=m.partner_id.id or False,
                        message_type="comment", subtype_xmlid="mail.mt_comment",
                        attachment_ids=m.attachment_ids.ids)
                else:
                    mm = conv.channel_id.message_post(
                        body=m.body or "[message]",
                        message_type="notification", subtype_xmlid="mail.mt_note")
                m.write({"channel_id": conv.channel_id.id, "mail_message_id": mm.id})
