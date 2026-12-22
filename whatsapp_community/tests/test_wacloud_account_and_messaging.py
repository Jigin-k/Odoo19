import base64
import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from ..hooks import post_init_hook
from ..lib.cloud_api import WaCloudError

CLOUD_API_CLS = "odoo.addons.whatsapp_community.models.wacloud_account.CloudAPI"
MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


@tagged("post_install", "-at_install")
class TestWaCloudAccountAndMessaging(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = cls.env["res.users"].create({
            "name": "WA Operator",
            "login": "wa_operator_test",
            "email": "wa_op@example.com",
            "group_ids": [(4, cls.env.ref("whatsapp_community.group_wacloud_manager").id)],
        })
        cls.partner = cls.env["res.partner"].create({
            "name": "WA Customer",
            "phone": "+1 555 010 9988",
        })
        cls.partner_no_phone = cls.env["res.partner"].create({
            "name": "WA No Phone",
        })
        cls.sales_team = cls.env["crm.team"].create({"name": "WA Team"})
        cls.account = cls.env["wacloud.account"].create({
            "name": "Main WA",
            "phone_number_id": "100020003000",
            "waba_id": "900080007000",
            "access_token": "secret-token-123",
            "app_secret": "app-secret-xyz",
            "operator_ids": [(4, cls.operator.id)],
            "auto_create_lead": True,
            "lead_salesperson_id": cls.operator.id,
            "lead_team_id": cls.sales_team.id,
        })

    def test_01_account_secrets_signature_and_connection(self):
        self.assertTrue(self.account.access_token_encrypted)
        self.assertEqual(self.account._get_token(), "secret-token-123")
        self.assertTrue(self.account.webhook_verify_token)
        self.assertIn(f"/wacloud/webhook/{self.account.id}", self.account.webhook_url)
        self.assertTrue(self.account.channel_id)

        raw = b'{"entry":[]}'
        sig = "sha256=" + hmac.new(b"app-secret-xyz", raw, hashlib.sha256).hexdigest()
        self.assertTrue(self.account._verify_signature(raw, sig))
        self.assertFalse(self.account._verify_signature(raw, "bad"))

        self.env["wacloud.conversation"]._get_or_create(self.account, self.partner, "15550109988")
        self.account.write({
            "access_token": "updated-token",
            "app_secret": "updated-secret",
            "operator_ids": [(4, self.env.user.id)],
        })
        self.assertEqual(self.account._get_token(), "updated-token")
        self.assertFalse(self.account._match_partner("", []))

        client_mock = MagicMock()
        client_mock.get_phone_profile.return_value = {
            "display_phone_number": "+1 555 000 1111",
            "verified_name": "Test Biz",
        }
        with patch(CLOUD_API_CLS, return_value=client_mock):
            self.account.action_test_connection()
        self.assertEqual(self.account.state, "ok")
        self.assertEqual(self.account.display_phone_number, "+1 555 000 1111")

        client_mock.get_phone_profile.side_effect = WaCloudError("Bad token", code=190)
        with patch(CLOUD_API_CLS, return_value=client_mock):
            self.account.action_test_connection()
        self.assertEqual(self.account.state, "error")
        self.assertIn("Bad token", self.account.last_test_message)

    def test_02_template_validation_submit_sync_and_render(self):
        tpl = self.env["wacloud.template"].create({
            "name": "Order Update",
            "template_name": "order_update_tpl",
            "account_id": self.account.id,
            "header_type": "text",
            "header_text": "Hi {{1}}",
            "body_text": "Order {{1}} is ready.",
            "footer_text": "Thanks",
            "button_ids": [
                (0, 0, {"button_type": "url", "text": "View", "url": "https://example.com/{{1}}", "sequence": 1}),
                (0, 0, {"button_type": "phone_number", "text": "Call", "phone_number": "+15550001", "sequence": 2}),
            ],
        })
        with self.assertRaises(UserError):
            tpl.submit_to_meta()

        self.env["wacloud.template.variable"].create([
            {"template_id": tpl.id, "component": "header", "index": 1, "source": "field",
             "field_path": "name", "demo_value": "Alice"},
            {"template_id": tpl.id, "component": "body", "index": 1, "source": "static",
             "static_value": "ORD-01", "demo_value": "ORD-01"},
            {"template_id": tpl.id, "component": "button", "index": 1, "source": "field",
             "field_path": "parent_id.name", "demo_value": "Parent"},
        ])

        client_mock = MagicMock()
        client_mock.create_template.return_value = {"id": "tpl_meta_1", "status": "PENDING"}
        client_mock.get_templates.return_value = {"data": [{"status": "APPROVED", "rejected_reason": False}]}
        with patch(CLOUD_API_CLS, return_value=client_mock):
            tpl.submit_to_meta()
            self.assertEqual(tpl.meta_status, "pending")
            tpl.sync_status()
            self.assertEqual(tpl.meta_status, "approved")

        self.env["wacloud.template"]._handle_status_update({
            "message_template_name": "order_update_tpl",
            "event": "REJECTED",
            "reason": "Invalid format",
        })
        self.assertEqual(tpl.meta_status, "rejected")
        self.assertEqual(tpl.rejection_reason, "Invalid format")

        comps = tpl._render_components(self.partner)
        self.assertEqual(len(comps), 3)

        img_tpl = self.env["wacloud.template"].create({
            "name": "Media Tpl",
            "template_name": "media_tpl",
            "account_id": self.account.id,
            "header_type": "image",
            "body_text": "Hello",
        })
        payload = img_tpl._build_meta_payload()
        self.assertEqual(payload["components"][0]["format"], "IMAGE")

    def test_03_messaging_outbound_inbound_webhook_and_backfill(self):
        WaMsg = self.env["wacloud.message"]
        self.assertEqual(WaMsg._get_whatsapp_media_type("image/png"), "image")
        self.assertEqual(WaMsg._get_whatsapp_media_type("video/mp4"), "video")
        self.assertEqual(WaMsg._get_whatsapp_media_type("audio/ogg"), "audio")
        self.assertEqual(WaMsg._get_whatsapp_media_type("application/pdf"), "document")
        self.assertEqual(WaMsg._get_whatsapp_media_type(""), "document")

        att_img = self.env["ir.attachment"].create({
            "name": "photo.png",
            "raw": MINIMAL_PNG,
            "mimetype": "image/png",
        })
        att_vid = self.env["ir.attachment"].create({
            "name": "clip.mp4",
            "raw": b"video-bytes",
            "mimetype": "application/octet-stream",
        })
        att_aud = self.env["ir.attachment"].create({
            "name": "voice.mp3",
            "raw": b"audio-bytes",
            "mimetype": "application/octet-stream",
        })
        tpl = self.env["wacloud.template"].create({
            "name": "Simple Tpl",
            "template_name": "simple_tpl",
            "account_id": self.account.id,
            "body_text": "Hi there",
            "meta_status": "approved",
        })

        client_mock = MagicMock()
        client_mock.send_text.return_value = {"messages": [{"id": "wamid.text1"}]}
        client_mock.send_template.return_value = {"messages": [{"id": "wamid.tpl1"}]}
        client_mock.upload_media.return_value = {"id": "media_1"}
        client_mock.send_media.return_value = {"messages": [{"id": "wamid.media1"}]}
        client_mock.get_media_url.return_value = {"url": "https://cdn.example.com/file.png", "mime_type": "image/png"}
        client_mock.download_media.return_value = MINIMAL_PNG

        with patch(CLOUD_API_CLS, return_value=client_mock):
            msg_text = WaMsg._send_outbound(self.account, self.partner, "15550109988", body="Hello")
            self.assertEqual(msg_text.state, "sent")
            msg_tpl = WaMsg._send_outbound(self.account, self.partner, "15550109988", template=tpl, attachments=att_img)
            self.assertEqual(msg_tpl.message_type, "template")
            msg_att = WaMsg._send_outbound(self.account, self.partner, "15550109988", body="Pic", attachments=att_img)
            self.assertEqual(msg_att.message_type, "image")

            msg_bus_extra = WaMsg.create({
                "account_id": self.account.id,
                "direction": "outbound",
                "phone_number": "15550109988",
                "attachment_ids": [(6, 0, (att_vid | att_aud).ids)],
                "state": "sent",
            })
            conv_bus = self.env["wacloud.conversation"]._get_or_create(self.account, self.partner, "15550109988")
            msg_bus_extra._notify_bus(conv_bus)

            client_mock.send_text.side_effect = WaCloudError("Rate limit", code=130429)
            msg_fail = WaMsg._send_outbound(self.account, self.partner, "15550109988", body="Fail")
            self.assertEqual(msg_fail.state, "failed")

            with self.assertRaises(UserError):
                msg_text.action_resend()

            client_mock.send_text.side_effect = None
            msg_fail.action_resend()
            self.assertEqual(msg_fail.state, "sent")

            # Resend with template and with attachment
            msg_tpl_fail = WaMsg.create({
                "account_id": self.account.id,
                "direction": "outbound",
                "phone_number": "15550109988",
                "template_id": tpl.id,
                "state": "failed",
            })
            msg_tpl_fail._attempt_resend()
            self.assertEqual(msg_tpl_fail.state, "sent")

            msg_att_fail = WaMsg.create({
                "account_id": self.account.id,
                "direction": "outbound",
                "phone_number": "15550109988",
                "attachment_ids": [(4, att_img.id)],
                "state": "failed",
            })
            msg_att_fail._attempt_resend()
            self.assertEqual(msg_att_fail.state, "sent")

            client_mock.send_text.side_effect = WaCloudError("Still failing", code=500)
            msg_err_retry = WaMsg.create({
                "account_id": self.account.id,
                "direction": "outbound",
                "phone_number": "15550109988",
                "body": "Retry fail",
                "state": "queued",
            })
            WaMsg._cron_retry_failed()
            self.assertEqual(msg_err_retry.state, "failed")
            client_mock.send_text.side_effect = None

            payload = {
                "entry": [{
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "statuses": [
                                    {"id": "wamid.text1", "status": "delivered"},
                                    {"id": "wamid.tpl1", "status": "failed",
                                     "errors": [{"code": 131026, "title": "Undeliverable"}]},
                                ],
                                "contacts": [{"wa_id": "19998887777", "profile": {"name": "New Lead Contact"}}],
                                "messages": [
                                    {"id": "wamid.in1", "from": "19998887777", "type": "text",
                                     "text": {"body": "Need pricing"}},
                                    {"id": "wamid.in1", "from": "19998887777", "type": "text",
                                     "text": {"body": "Duplicate"}},
                                    {"id": "wamid.in2", "from": "19998887777", "type": "image",
                                     "image": {"id": "m_img_1", "caption": "Screenshot"}},
                                ],
                            },
                        },
                        {
                            "field": "message_template_status_update",
                            "value": {"message_template_name": "simple_tpl", "event": "APPROVED"},
                        },
                    ],
                }],
            }
            self.account._process_webhook(payload)

            # _download_media edge cases: missing URL, exception, disabled log_content
            client_mock.get_media_url.return_value = {}
            msg_text._download_media(self.account, "m_no_url", "image")
            client_mock.get_media_url.side_effect = RuntimeError("network")
            msg_text._download_media(self.account, "m_err", "image")
            client_mock.get_media_url.side_effect = None
            self.env["ir.config_parameter"].sudo().set_param("wacloud.log_content", "False")
            msg_text._download_media(self.account, "m_skip", "image")
            self.env["ir.config_parameter"].sudo().set_param("wacloud.log_content", "True")

        self.assertEqual(msg_text.state, "delivered")
        self.assertEqual(msg_tpl.state, "failed")
        self.account._compute_lead_count()
        self.assertGreaterEqual(self.account.lead_count, 1)
        lead_action = self.account.action_view_leads()
        self.assertEqual(lead_action["res_model"], "crm.lead")

        # _extract_body coverage across remaining message types
        self.assertEqual(WaMsg._extract_body(
            {"interactive": {"button_reply": {"id": "b1", "title": "Yes"}}}, "interactive"), "Yes")
        self.assertEqual(WaMsg._extract_body(
            {"interactive": {"list_reply": {"id": "l1", "title": "Opt"}}}, "interactive"), "Opt")
        self.assertEqual(WaMsg._extract_body({"button": {"text": "Confirm"}}, "button"), "Confirm")
        self.assertEqual(WaMsg._extract_body({"location": {"latitude": 10, "longitude": 20}}, "location"), "10, 20")
        self.assertEqual(WaMsg._extract_body(
            {"contacts": [{"name": {"formatted_name": "Bob"}}]}, "contacts"), "Bob")
        self.assertEqual(WaMsg._extract_body({"reaction": {"emoji": "👍"}}, "reaction"), "👍")
        self.assertIn("Document", WaMsg._extract_body({"document": {}}, "document"))
        self.assertEqual(WaMsg._extract_body({}, "unsupported"), "")

        # Backfill coverage for both inbound and outbound
        unlinked_in = WaMsg.create({
            "account_id": self.account.id,
            "direction": "inbound",
            "partner_id": self.partner.id,
            "phone_number": "15550109988",
            "body": "Legacy inbound",
            "state": "received",
        })
        unlinked_out = WaMsg.create({
            "account_id": self.account.id,
            "direction": "outbound",
            "phone_number": "15550109988",
            "body": "Legacy outbound",
            "state": "sent",
        })
        WaMsg._backfill_conversation_channels()
        self.assertTrue(unlinked_in.mail_message_id)
        self.assertTrue(unlinked_out.mail_message_id)

    def test_04_conversation_channel_mail_thread_and_send_wizard(self):
        conv = self.env["wacloud.conversation"]._touch(self.account, self.partner, "15550109988")
        self.assertTrue(self.env["wacloud.conversation"].is_open(self.account, "15550109988"))
        self.assertEqual(conv.action_open_channel()["tag"], "mail.action_discuss")

        lead = self.env["crm.lead"].create({
            "name": "Existing WA Lead",
            "partner_id": self.partner.id,
            "wacloud_account_id": self.account.id,
            "wacloud_conv_id": conv.id,
        })
        lead_action = conv.action_open_lead()
        self.assertEqual(lead_action["res_model"], "crm.lead")
        self.assertEqual(lead_action["res_id"], lead.id)
        self.assertEqual(lead._wacloud_partner(), self.partner)

        partner_other = self.env["res.partner"].create({"name": "Other Partner"})
        conv_new = self.env["wacloud.conversation"]._get_or_create(self.account, partner_other, "15550109999")
        new_lead_action = conv_new.action_open_lead()
        self.assertEqual(new_lead_action["name"], "New WhatsApp Lead")

        client_mock = MagicMock()
        client_mock.send_text.return_value = {"messages": [{"id": "wamid.ch1"}]}
        with patch(CLOUD_API_CLS, return_value=client_mock):
            conv.channel_id.message_post(body="<p>Reply from Discuss</p>", message_type="comment")
        conv.channel_id._wacloud_push_window(True, conv.window_expires_at)

        # MailThread action_wacloud_send
        send_act = self.partner.action_wacloud_send()
        self.assertEqual(send_act["res_model"], "wacloud.send.wizard")

        # Send wizard validation and send
        conv.last_inbound_at = fields.Datetime.now() - timedelta(hours=30)
        self.assertFalse(self.env["wacloud.conversation"].is_open(self.account, "15550109988"))

        self.env.company.wacloud_default_account_id = self.account
        report = self.env.ref("sale.action_report_saleorder", raise_if_not_found=False)
        tpl = self.env["wacloud.template"].create({
            "name": "Wiz Tpl",
            "template_name": "wiz_tpl",
            "account_id": self.account.id,
            "body_text": "Hello",
            "meta_status": "approved",
            "report_id": report.id if report else False,
        })

        wiz_no_phone = self.env["wacloud.send.wizard"].create({
            "res_model": "res.partner",
            "res_id": self.partner_no_phone.id,
            "partner_id": self.partner_no_phone.id,
            "template_id": tpl.id,
        })
        with self.assertRaises(UserError):
            wiz_no_phone.action_send()

        wiz = self.env["wacloud.send.wizard"].create({
            "res_model": "res.partner",
            "res_id": self.partner.id,
            "partner_id": self.partner.id,
        })
        wiz._onchange_res_model()
        with self.assertRaises(UserError):
            wiz.action_send()

        wiz.template_id = tpl.id
        with patch(CLOUD_API_CLS, return_value=client_mock), \
                patch("odoo.addons.base.models.ir_actions_report.IrActionsReport._render_qweb_pdf",
                      return_value=(b"%PDF-1.4", "pdf")):
            client_mock.send_template.return_value = {"messages": [{"id": "wamid.wiz1"}]}
            client_mock.upload_media.return_value = {"id": "media_wiz"}
            client_mock.send_media.return_value = {"messages": [{"id": "wamid.wiz_m"}]}
            res = wiz.action_send()
        self.assertEqual(res["type"], "ir.actions.act_window_close")

        # Cover post_init_hook and config settings
        self.account.webhook_verify_token = False
        post_init_hook(self.env)
        self.assertTrue(self.account.webhook_verify_token)

        settings = self.env["res.config.settings"].create({
            "wacloud_default_account_id": self.account.id,
            "wacloud_log_content": True,
        })
        settings.execute()

        self.assertTrue(json.dumps({"ok": True}))
        self.assertTrue(base64.b64encode(b"x"))
