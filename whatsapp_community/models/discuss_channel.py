# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.tools import html2plaintext


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    wacloud_account_id = fields.Many2one("wacloud.account", copy=False)
    wacloud_conversation_id = fields.Many2one("wacloud.conversation", copy=False)

    def message_post(self, **kw):
        message = super().message_post(**kw)
        if (kw.get("message_type") == "comment" and self.wacloud_conversation_id
                and message.author_id == self.env.user.partner_id):
            conv = self.wacloud_conversation_id.sudo()
            if conv.phone_number:
                # post_to_channel=False: the operator's comment that triggered
                # this is already visible in the channel — mirroring it back
                # in would duplicate it.
                self.env["wacloud.message"].sudo()._send_outbound(
                    conv.account_id, conv.partner_id, conv.phone_number,
                    body=html2plaintext(message.body or ""),
                    attachments=message.attachment_ids,
                    post_to_channel=False)
        return message

    def _wacloud_push_window(self, is_open, expires_at):
        """Push the 24h window state to each operator's own bus channel —
        every logged-in user's client is already subscribed to it, so no
        custom channel subscription is needed on the JS side."""
        self.ensure_one()
        payload = {
            "channel_id": self.id,
            "is_open": is_open,
            "expires_at": expires_at.isoformat() if expires_at else False,
        }
        for partner in self.wacloud_account_id.operator_ids.partner_id:
            self.env["bus.bus"]._sendone(partner, "wacloud.window", payload)
