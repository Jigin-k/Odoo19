# -*- coding: utf-8 -*-
from odoo import fields, models


class WaCloudBotMenu(models.Model):
    _name = "wacloud.bot.menu"
    _description = "WhatsApp Bot Menu"

    name = fields.Char(required=True)
    bot_id = fields.Many2one("wacloud.bot", ondelete="cascade")
    menu_type = fields.Selection([
        ("buttons", "Buttons (max 3)"), ("list", "List"),
    ], default="buttons", required=True)
    header = fields.Char()
    body = fields.Text(required=True)
    footer = fields.Char()
    option_ids = fields.One2many("wacloud.bot.menu.option", "menu_id")

    def _send(self, account, partner, number):
        """Build an interactive payload from this menu's options and send it."""
        self.ensure_one()
        options = self.option_ids.sorted("sequence")
        interactive = {"type": self.menu_type == "list" and "list" or "button",
                        "body": {"text": self.body}}
        if self.header:
            interactive["header"] = {"type": "text", "text": self.header}
        if self.footer:
            interactive["footer"] = {"text": self.footer}

        if self.menu_type == "buttons":
            interactive["action"] = {
                "buttons": [{
                    "type": "reply",
                    "reply": {"id": opt.option_id, "title": opt.title[:20]},
                } for opt in options[:3]],
            }
        else:
            interactive["action"] = {
                "button": "Menu",
                "sections": [{
                    "title": self.name[:24],
                    "rows": [{
                        "id": opt.option_id, "title": opt.title[:24],
                        "description": (opt.description or "")[:72],
                    } for opt in options],
                }],
            }
        account._get_client().send_interactive(number, interactive)
