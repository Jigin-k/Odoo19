# -*- coding: utf-8 -*-
import logging
import time

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Messages sent per second (Meta allows up to ~80/s; we use 20/s to be safe)
_SEND_INTERVAL_S = 0.05   # 50 ms between sends
_BATCH_SIZE      = 50     # recipients processed per cron run


class WaCloudBroadcast(models.Model):
    _name = "wacloud.broadcast"
    _description = "WhatsApp Broadcast Campaign"
    _order = "id desc"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    # ── Identity ──────────────────────────────────────────────────────────────
    name = fields.Char(required=True, tracking=True)
    account_id = fields.Many2one(
        "wacloud.account", required=True, tracking=True,
        help="The WhatsApp Cloud API account that will send the messages.",
    )

    # ── Message content ───────────────────────────────────────────────────────
    mode = fields.Selection([
        ("freeform", "Free-form Message"),
        ("template", "Approved Template"),
    ], default="freeform", required=True, tracking=True,
        help="Free-form messages only reach contacts within their 24-h window. "
             "Use an approved template for unrestricted broadcast.")
    body = fields.Text(tracking=True)
    template_id = fields.Many2one(
        "wacloud.template", tracking=True,
        domain="[('meta_status', '=', 'approved')]",
    )
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "wacloud_broadcast_attachment_rel",
        "broadcast_id", "attachment_id",
        string="Attachments",
    )

    # ── Recipients ────────────────────────────────────────────────────────────
    contact_list_ids = fields.Many2many(
        "wacloud.contact.list",
        "wacloud_broadcast_list_rel",
        "broadcast_id", "list_id",
        string="Contact Lists",
    )
    partner_ids = fields.Many2many(
        "res.partner",
        "wacloud_broadcast_partner_rel",
        "broadcast_id", "partner_id",
        string="Additional Contacts",
        domain="[('phone', '!=', False)]",
    )

    # ── State & timing ────────────────────────────────────────────────────────
    state = fields.Selection([
        ("draft",     "Draft"),
        ("running",   "Sending"),
        ("done",      "Done"),
        ("cancelled", "Cancelled"),
    ], default="draft", tracking=True, index=True)
    scheduled_at = fields.Datetime(
        string="Schedule For",
        help="Leave blank to send immediately when you click Send.",
    )
    started_at  = fields.Datetime(readonly=True)
    finished_at = fields.Datetime(readonly=True)

    # ── Stats (computed from log_ids) ─────────────────────────────────────────
    log_ids     = fields.One2many("wacloud.broadcast.log", "broadcast_id")
    total_count = fields.Integer(compute="_compute_stats", store=True)
    sent_count  = fields.Integer(compute="_compute_stats", store=True)
    failed_count = fields.Integer(compute="_compute_stats", store=True)
    pending_count = fields.Integer(compute="_compute_stats", store=True)
    progress = fields.Float(compute="_compute_stats", store=True,
                            string="Progress (%)", digits=(6, 1))

    # ─────────────────────────────────────────────────────────────────────────
    @api.depends("log_ids.state")
    def _compute_stats(self):
        for rec in self:
            logs = rec.log_ids
            total   = len(logs)
            sent    = sum(1 for log in logs if log.state == "sent")
            failed  = sum(1 for log in logs if log.state == "failed")
            pending = sum(1 for log in logs if log.state == "pending")
            rec.total_count   = total
            rec.sent_count    = sent
            rec.failed_count  = failed
            rec.pending_count = pending
            processed = sent + failed
            rec.progress = round(processed / total * 100, 1) if total else 0.0

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _get_all_partners(self):
        """Return a deduplicated recordset of all targeted partners."""
        self.ensure_one()
        partners = self.partner_ids
        for lst in self.contact_list_ids:
            partners |= lst.partner_ids
        return partners

    @staticmethod
    def _resolve_phone(partner):
        """Return a clean digits-only phone number for a partner."""
        raw = partner.phone or partner.mobile or ""
        cleaned = "".join(c for c in raw if c.isdigit())
        return cleaned

    # ── User actions ──────────────────────────────────────────────────────────
    def action_send(self):
        self.ensure_one()
        if self.state not in ("draft", "running"):
            raise UserError(self.env._("Only draft or in-progress campaigns can be sent."))

        if self.state == "draft":
            if self.mode == "freeform" and not self.body and not self.attachment_ids:
                raise UserError(
                    self.env._("Please enter a message body or attach a file before sending.")
                )
            if self.mode == "template" and not self.template_id:
                raise UserError(
                    self.env._("Please select an approved WhatsApp template before sending.")
                )

            partners = self._get_all_partners()
            if not partners:
                raise UserError(
                    self.env._("No contacts found. Add a Contact List or select recipients.")
                )

            # Create one log entry per unique partner
            Log = self.env["wacloud.broadcast.log"]
            Log.create([{
                "broadcast_id": self.id,
                "partner_id": p.id,
                "phone_number": self._resolve_phone(p),
                "state": "pending",
            } for p in partners])

            self.write({
                "state": "running",
                "started_at": fields.Datetime.now(),
            })
            self.message_post(
                body=self.env._(
                    "Broadcast started — %(n)d recipients queued.",
                    n=len(partners)
                )
            )

        # Process queued messages immediately
        self._process_batch()
        return True

    def action_cancel(self):
        for rec in self:
            if rec.state not in ("draft", "running"):
                continue
            rec.log_ids.filtered(
                lambda log: log.state == "pending"
            ).write({"state": "cancelled"})
            rec.write({
                "state": "cancelled",
                "finished_at": fields.Datetime.now(),
            })
            rec.message_post(body=self.env._("Broadcast cancelled."))

    def action_view_logs(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Recipients — %s", self.name),
            "res_model": "wacloud.broadcast.log",
            "view_mode": "list",
            "domain": [("broadcast_id", "=", self.id)],
            "context": {"default_broadcast_id": self.id},
        }

    def action_view_sent_logs(self):
        action = self.action_view_logs()
        action["domain"].append(("state", "=", "sent"))
        action["name"] = self.env._("Sent — %s", self.name)
        return action

    def action_view_failed_logs(self):
        action = self.action_view_logs()
        action["domain"].append(("state", "=", "failed"))
        action["name"] = self.env._("Failed — %s", self.name)
        return action

    # ── Cron / background processing ─────────────────────────────────────────
    @api.model
    def _cron_process_broadcasts(self):
        """Entry point called by the ir.cron every minute.
        Handles both scheduled and immediately-triggered sends."""
        now = fields.Datetime.now()
        domain = [
            "|",
            ("state", "=", "running"),
            "&",
            ("state", "=", "draft"),
            ("scheduled_at", "<=", now),
        ]
        for broadcast in self.search(domain):
            try:
                broadcast.action_send()
            except Exception:
                _logger.exception(
                    "wacloud broadcast: error processing broadcast id=%s", broadcast.id
                )

    def _process_batch(self):
        """Process pending log entries for this broadcast synchronously in batches."""
        self.ensure_one()
        WaMsg   = self.env["wacloud.message"].sudo()
        account  = self.account_id
        template = self.template_id if self.mode == "template" else None
        atts     = self.attachment_ids or self.env["ir.attachment"]
        body     = self.body or ""

        while True:
            pending = self.env["wacloud.broadcast.log"].search(
                [("broadcast_id", "=", self.id), ("state", "=", "pending")],
                order="id asc",
                limit=_BATCH_SIZE,
            )

            if not pending:
                break

            for log in pending:
                try:
                    if not log.phone_number:
                        log.write({
                            "state": "failed",
                            "failure_reason": "No phone number on contact",
                        })
                        continue

                    msg = WaMsg._send_outbound(
                        account,
                        log.partner_id,
                        log.phone_number,
                        body=body,
                        template=template,
                        attachments=atts if atts else None,
                        post_to_channel=False,
                    )
                    log.write({
                        "state": "sent" if msg.state != "failed" else "failed",
                        "message_id": msg.id,
                        "failure_reason": msg.failure_reason if msg.state == "failed" else False,
                    })
                except Exception as exc:
                    _logger.warning(
                        "wacloud broadcast %s: failed to send to %s — %s",
                        self.id, log.phone_number, exc,
                    )
                    log.write({
                        "state": "failed",
                        "failure_reason": str(exc)[:250],
                    })

                time.sleep(_SEND_INTERVAL_S)

        # Mark broadcast complete
        self.write({
            "state": "done",
            "finished_at": fields.Datetime.now(),
        })
        self.message_post(body=self.env._(
            "Broadcast complete. Sent: %(s)d  Failed: %(f)d  Total: %(t)d",
            s=self.sent_count,
            f=self.failed_count,
            t=self.total_count,
        ))

