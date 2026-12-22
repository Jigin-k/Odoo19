# -*- coding: utf-8 -*-
import hashlib
import hmac
import logging
import secrets

from odoo import api, fields, models

from ..lib import crypto
from ..lib.cloud_api import CloudAPI, WaCloudError

_logger = logging.getLogger(__name__)


class WaCloudAccount(models.Model):
    _name = "wacloud.account"
    _description = "WhatsApp Cloud Account"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one("res.company", required=True,
                                  default=lambda s: s.env.company)
    active = fields.Boolean(default=True)

    phone_number_id = fields.Char("Phone Number ID", required=True)
    waba_id = fields.Char("WhatsApp Business Account ID", required=True)
    display_phone_number = fields.Char()
    graph_api_version = fields.Char(default="v22.0", required=True)

    # secrets: write-only transient field + encrypted storage.
    access_token = fields.Char(store=False,
                                help="Paste the permanent token. Stored encrypted; "
                                     "never shown again after saving.")
    access_token_encrypted = fields.Char(groups="base.group_system")
    app_secret = fields.Char(store=False,
                              help="Paste the Meta app secret. Stored encrypted.")
    app_secret_encrypted = fields.Char(groups="base.group_system")

    webhook_verify_token = fields.Char(readonly=True, copy=False)
    webhook_url = fields.Char(compute="_compute_webhook_url")

    channel_id = fields.Many2one("discuss.channel", copy=False, readonly=True)
    operator_ids = fields.Many2many("res.users", string="Operators")
    bot_id = fields.Many2one("wacloud.bot")
    auto_create_partner = fields.Boolean(default=True)

    # ── CRM Lead Auto-Creation ──────────────────────────────────────────────
    auto_create_lead = fields.Boolean(
        string="Auto-create CRM Lead",
        default=False,
        help="Automatically create a CRM lead when an unknown (new) contact sends their first message."
    )
    lead_salesperson_id = fields.Many2one(
        "res.users",
        string="Default Salesperson",
        help="Assign this salesperson to auto-created WhatsApp leads.",
        domain="[('share', '=', False)]",
    )
    lead_team_id = fields.Many2one(
        "crm.team",
        string="Default Sales Team",
        help="Assign this sales team to auto-created WhatsApp leads.",
    )
    lead_count = fields.Integer(
        string="Leads", compute="_compute_lead_count"
    )

    def _compute_lead_count(self):
        if "crm.lead" not in self.env:
            for acc in self:
                acc.lead_count = 0
            return
        data = self.env["crm.lead"].sudo()._read_group(
            [("wacloud_account_id", "in", self.ids)],
            ["wacloud_account_id"],
            ["__count"],
        )
        mapped = {account.id: count for account, count in data}
        for acc in self:
            acc.lead_count = mapped.get(acc.id, 0)

    def action_view_leads(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "WhatsApp Leads",
            "res_model": "crm.lead",
            "view_mode": "list,form",
            "domain": [("wacloud_account_id", "=", self.id)],
            "context": {"default_wacloud_account_id": self.id},
        }

    state = fields.Selection([
        ("not_tested", "Not tested"),
        ("ok", "Connected"),
        ("error", "Error"),
    ], default="not_tested")
    last_test_message = fields.Char(readonly=True)

    _uniq_phone_number_id = models.Constraint(
        "unique(phone_number_id)",
        "This Phone Number ID is already connected to another account.",
    )

    # -- secrets handling --------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault("webhook_verify_token", secrets.token_urlsafe(24))
            if vals.get("access_token"):
                vals["access_token_encrypted"] = crypto.encrypt(self.env, vals.pop("access_token"))
            if vals.get("app_secret"):
                vals["app_secret_encrypted"] = crypto.encrypt(self.env, vals.pop("app_secret"))
        recs = super().create(vals_list)
        recs._ensure_channel()
        return recs

    def write(self, vals):
        vals = dict(vals)
        if vals.get("access_token"):
            vals["access_token_encrypted"] = crypto.encrypt(self.env, vals.pop("access_token"))
        if vals.get("app_secret"):
            vals["app_secret_encrypted"] = crypto.encrypt(self.env, vals.pop("app_secret"))
        res = super().write(vals)
        if "operator_ids" in vals:
            for acc in self.filtered("channel_id"):
                acc.channel_id.add_members(partner_ids=acc.operator_ids.partner_id.ids)
            conversations = self.env["wacloud.conversation"].sudo().search(
                [("account_id", "in", self.ids), ("channel_id", "!=", False)])
            for conv in conversations:
                conv.channel_id.add_members(
                    partner_ids=conv.account_id.operator_ids.partner_id.ids)
        return res

    def _get_token(self):
        self.ensure_one()
        return crypto.decrypt(self.env, self.sudo().access_token_encrypted)

    def _get_client(self):
        self.ensure_one()
        return CloudAPI(self._get_token(), self.phone_number_id, self.graph_api_version)

    # -- webhook helpers -----------------------------------------------------
    def _compute_webhook_url(self):
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url")
        for acc in self:
            acc.webhook_url = f"{base}/wacloud/webhook/{acc.id}" if acc.id else False

    def _verify_signature(self, raw_body, header):
        self.ensure_one()
        secret = crypto.decrypt(self.env, self.sudo().app_secret_encrypted)
        if not secret or not header.startswith("sha256="):
            return False
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, header.split("sha256=", 1)[1])

    # -- actions ---------------------------------------------------------
    def action_test_connection(self):
        for acc in self:
            try:
                prof = acc._get_client().get_phone_profile()
                acc.display_phone_number = prof.get("display_phone_number")
                acc.state = "ok"
                label = (prof.get("verified_name") or prof.get("display_phone_number")
                         or acc.phone_number_id)
                acc.last_test_message = self.env._("Connected: %s", label)
            except WaCloudError as e:
                acc.state = "error"
                acc.last_test_message = str(e)

    def _ensure_channel(self):
        Channel = self.env["discuss.channel"]
        for acc in self.filtered(lambda a: not a.channel_id):
            acc.channel_id = Channel.create({
                "name": f"WhatsApp: {acc.name}",
                "channel_type": "channel",
                "wacloud_account_id": acc.id,
            })
            if acc.operator_ids:
                acc.channel_id.add_members(partner_ids=acc.operator_ids.partner_id.ids)

    # -- webhook processing (called from controller) --------------------
    def _process_webhook(self, payload):
        self.ensure_one()
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                field = change.get("field")
                value = change.get("value", {})
                if field == "messages":
                    for status in value.get("statuses", []):
                        self._handle_status(status)
                    for msg in value.get("messages", []):
                        self._handle_inbound(msg, value.get("contacts", []))
                elif field == "message_template_status_update":
                    self.env["wacloud.template"].sudo()._handle_status_update(value)

    def _handle_status(self, status):
        Msg = self.env["wacloud.message"].sudo()
        rec = Msg.search([("wa_message_id", "=", status.get("id"))], limit=1)
        if rec:
            rec._apply_status(status)

    def _handle_inbound(self, msg, contacts):
        self.ensure_one()
        Msg = self.env["wacloud.message"].sudo()
        if Msg.search_count([("wa_message_id", "=", msg.get("id"))]):
            return  # Meta retries webhooks: dedupe on wamid
        tail = (msg.get("from") or "")[-9:]
        is_new_contact = bool(tail) and not self.env["res.partner"].sudo().search(
            [("phone", "like", tail)], limit=1
        )
        partner = self._match_partner(msg.get("from"), contacts)
        conv = self.env["wacloud.conversation"].sudo()._touch(self, partner, msg.get("from"))
        record = Msg._store_inbound(self, partner, msg, channel=conv.channel_id)
        record._post_to_inbox()
        record._notify_bus(conv)
        self.bot_id and self.bot_id.sudo()._process_inbound(self, partner, msg, record)
        # ── CRM Lead auto-creation ──────────────────────────────────────────
        if self.auto_create_lead and is_new_contact and partner:
            self.sudo()._create_whatsapp_lead(partner, msg, conv)


    def _match_partner(self, number, contacts):
        Partner = self.env["res.partner"].sudo()
        if not number:
            return Partner.browse()
        tail = number[-9:]
        p = Partner.search([("phone", "like", tail)], limit=1)
        if not p and self.auto_create_partner:
            name = number
            for c in contacts:
                if c.get("wa_id") == number:
                    name = (c.get("profile") or {}).get("name") or number
            p = Partner.create({"name": name, "phone": number})
        return p

    def _create_whatsapp_lead(self, partner, msg, conv):
        """Create a CRM lead for a first-time WhatsApp contact."""
        if "crm.lead" not in self.env:
            return
        existing = self.env["crm.lead"].sudo().search([
            ("wacloud_account_id", "=", self.id),
            ("partner_id", "=", partner.id),
        ], limit=1)
        if existing:
            return
        body_text = ""
        mtype = msg.get("type", "text")
        if mtype == "text":
            body_text = (msg.get("text") or {}).get("body", "")
        else:
            body_text = f"[{mtype} message received]"
        lead_name = f"WhatsApp Enquiry — {partner.name}"
        vals = {
            "name": lead_name,
            "partner_id": partner.id,
            "phone": partner.phone or "",
            "type": "lead",
            "description": f"<p><b>Source:</b> WhatsApp</p><p><b>First message:</b> {body_text}</p>",
            "wacloud_account_id": self.id,
            "wacloud_conv_id": conv.id,
        }
        if self.lead_salesperson_id:
            vals["user_id"] = self.lead_salesperson_id.id
        if self.lead_team_id:
            vals["team_id"] = self.lead_team_id.id
        lead = self.env["crm.lead"].sudo().create(vals)
        lead.message_post(
            body=f"<b>\U0001f4f1 WhatsApp Lead</b><br/>Phone: {partner.phone}<br/>Message: {body_text}",
            subtype_xmlid="mail.mt_note",
        )
        _logger.info("wacloud: created CRM lead id=%s for partner %s from %s",
                     lead.id, partner.name, self.name)


