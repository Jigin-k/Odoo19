from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from odoo import Command, fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

CLOUD_API_CLS = "odoo.addons.whatsapp_community.models.wacloud_account.CloudAPI"


@tagged("post_install", "-at_install")
class TestWaCloudBroadcastBotAutomation(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.users"].sudo().browse(cls.env.user.id).group_ids |= (
            cls.env.ref("whatsapp_community.group_wacloud_manager")
            | cls.env.ref("sales_team.group_sale_salesman")
            | cls.env.ref("purchase.group_purchase_user")
            | cls.env.ref("stock.group_stock_user")
        )
        cls.partner_a.phone = "+1 555 111 2222"
        cls.partner_no_phone = cls.env["res.partner"].create({"name": "No Phone Partner"})
        cls.account = cls.env["wacloud.account"].create({
            "name": "Broadcast & Bot WA",
            "phone_number_id": "200030004000",
            "waba_id": "800070006000",
            "access_token": "tok-broadcast",
        })
        cls.tpl = cls.env["wacloud.template"].create({
            "name": "Reminder Tpl",
            "template_name": "reminder_tpl",
            "account_id": cls.account.id,
            "category": "utility",
            "body_text": "Hi {{1}}",
            "meta_status": "approved",
        })

    def test_01_contact_list_and_broadcast(self):
        clist = self.env["wacloud.contact.list"].create({
            "name": "VIP Customers",
            "partner_ids": [(4, self.partner_a.id)],
        })
        self.assertEqual(clist.count, 1)
        self.assertEqual(clist.action_view_contacts()["res_model"], "res.partner")

        broadcast = self.env["wacloud.broadcast"].create({
            "name": "Promo Blast",
            "account_id": self.account.id,
            "mode": "freeform",
        })
        with self.assertRaises(UserError):
            broadcast.action_send()

        broadcast.body = "Flash sale!"
        with self.assertRaises(UserError):
            broadcast.action_send()

        broadcast.write({
            "contact_list_ids": [(4, clist.id)],
            "partner_ids": [(4, self.partner_no_phone.id)],
        })

        client_mock = MagicMock()
        client_mock.send_text.return_value = {"messages": [{"id": "wamid.bc1"}]}
        with patch(CLOUD_API_CLS, return_value=client_mock), \
                patch("odoo.addons.whatsapp_community.models.wacloud_broadcast.time.sleep"):
            broadcast.action_send()

        self.assertEqual(broadcast.state, "done")
        self.assertEqual(broadcast.total_count, 2)
        self.assertEqual(broadcast.sent_count, 1)
        self.assertEqual(broadcast.failed_count, 1)
        self.assertEqual(broadcast.action_view_logs()["res_model"], "wacloud.broadcast.log")
        self.assertEqual(broadcast.action_view_sent_logs()["res_model"], "wacloud.broadcast.log")
        self.assertEqual(broadcast.action_view_failed_logs()["res_model"], "wacloud.broadcast.log")

        # Cancel on done broadcast is a no-op
        broadcast.action_cancel()
        self.assertEqual(broadcast.state, "done")

        with self.assertRaises(UserError):
            broadcast.action_send()

        # Exception branch inside _process_batch
        err_bc = self.env["wacloud.broadcast"].create({
            "name": "Error Blast",
            "account_id": self.account.id,
            "mode": "freeform",
            "body": "Boom",
            "partner_ids": [(4, self.partner_a.id)],
        })
        client_mock.send_text.side_effect = RuntimeError("unexpected")
        with patch(CLOUD_API_CLS, return_value=client_mock), \
                patch("odoo.addons.whatsapp_community.models.wacloud_broadcast.time.sleep"):
            err_bc.action_send()
        self.assertEqual(err_bc.failed_count, 1)
        client_mock.send_text.side_effect = None

        sched_bc = self.env["wacloud.broadcast"].create({
            "name": "Scheduled Tpl Blast",
            "account_id": self.account.id,
            "mode": "template",
            "scheduled_at": fields.Datetime.now() - timedelta(minutes=5),
            "partner_ids": [(4, self.partner_a.id)],
        })
        with self.assertRaises(UserError):
            sched_bc.action_send()
        sched_bc.template_id = self.tpl.id
        with patch(CLOUD_API_CLS, return_value=client_mock), \
                patch("odoo.addons.whatsapp_community.models.wacloud_broadcast.time.sleep"):
            client_mock.send_template.return_value = {"messages": [{"id": "wamid.bc2"}]}
            self.env["wacloud.broadcast"]._cron_process_broadcasts()
        self.assertEqual(sched_bc.state, "done")

        draft_bc = self.env["wacloud.broadcast"].create({
            "name": "Cancelled Blast",
            "account_id": self.account.id,
            "mode": "freeform",
            "body": "Cancel me",
        })
        draft_bc.action_cancel()
        self.assertEqual(draft_bc.state, "cancelled")

    def test_02_bot_rules_menus_sessions_and_lookup(self):
        bot = self.env["wacloud.bot"].create({
            "name": "Support Bot",
            "account_id": self.account.id,
            "handoff_timeout_hours": 1,
        })
        menu = self.env["wacloud.bot.menu"].create({
            "name": "Main Menu",
            "bot_id": bot.id,
            "menu_type": "buttons",
            "header": "Choose",
            "body": "How can we help?",
            "footer": "Reply below",
            "option_ids": [
                (0, 0, {"title": "Hours", "option_id": "opt_hours", "next_action": "text",
                        "response_text": "Open 9-5", "sequence": 1}),
                (0, 0, {"title": "Agent", "option_id": "opt_agent", "next_action": "handoff",
                        "sequence": 2}),
                (0, 0, {"title": "Done", "option_id": "opt_end", "next_action": "end",
                        "sequence": 3}),
            ],
        })
        list_menu = self.env["wacloud.bot.menu"].create({
            "name": "List Menu",
            "bot_id": bot.id,
            "menu_type": "list",
            "body": "Pick a topic",
            "option_ids": [
                (0, 0, {"title": "Sub", "option_id": "opt_sub", "description": "Open sub",
                        "next_action": "menu", "next_menu_id": menu.id}),
            ],
        })

        partner_model = self.env["ir.model"]._get("res.partner")
        with self.assertRaises(ValidationError):
            self.env["wacloud.bot.rule"].create({
                "bot_id": bot.id,
                "name": "Bad Lookup",
                "response_type": "lookup",
            })

        self.env["wacloud.bot.rule"].create([
            {"bot_id": bot.id, "name": "Welcome", "trigger_type": "welcome", "sequence": 1,
             "response_type": "text", "response_text": "Welcome!"},
            {"bot_id": bot.id, "name": "Menu", "trigger_type": "keyword", "keywords": "menu",
             "match_type": "exact", "sequence": 2, "response_type": "menu", "menu_id": menu.id},
            {"bot_id": bot.id, "name": "List", "trigger_type": "keyword", "keywords": "topics",
             "match_type": "starts_with", "sequence": 3, "response_type": "menu", "menu_id": list_menu.id},
            {"bot_id": bot.id, "name": "Lookup", "trigger_type": "regex", "keywords": r"find\s+\w+",
             "sequence": 4, "response_type": "lookup", "lookup_model_id": partner_model.id,
             "lookup_search_field": "name", "lookup_pattern": r"find\s+(\w+)",
             "lookup_partner_field": "id", "lookup_found_text": "Found {{name}}"},
            {"bot_id": bot.id, "name": "Tpl", "trigger_type": "keyword", "keywords": "tpl",
             "match_type": "contains", "sequence": 5, "response_type": "template", "template_id": self.tpl.id},
            {"bot_id": bot.id, "name": "Handoff", "trigger_type": "keyword", "keywords": "human",
             "match_type": "exact", "sequence": 6, "response_type": "handoff"},
        ])

        client_mock = MagicMock()
        client_mock.send_text.return_value = {"messages": [{"id": "wamid.bot1"}]}
        client_mock.send_template.return_value = {"messages": [{"id": "wamid.bot2"}]}
        client_mock.send_interactive.return_value = {"messages": [{"id": "wamid.bot3"}]}

        WaMsg = self.env["wacloud.message"]
        with patch(CLOUD_API_CLS, return_value=client_mock):
            m1 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "hi"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m1))

            m2 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "menu"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m2))

            m3 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "Hours"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {
                "from": "15551112222",
                "interactive": {"button_reply": {"id": "opt_hours"}},
            }, m3))

            m4 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "topics now"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m4))

            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {
                "from": "15551112222",
                "interactive": {"list_reply": {"id": "opt_sub"}},
            }, m4))

            self.assertFalse(bot._process_inbound(self.account, self.partner_a, {
                "from": "15551112222",
                "button": {"payload": "opt_agent"},
            }, m4))
            # While handed off before timeout, bot stays silent
            self.assertFalse(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m4))

            session = self.env["wacloud.bot.session"].search([("phone_number", "=", "15551112222")], limit=1)
            session.last_interaction_at = fields.Datetime.now() - timedelta(hours=3)
            # Timeout resets handoff -> falls back to menu/rule
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m2))
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {
                "from": "15551112222",
                "button": {"payload": "opt_end"},
            }, m4))

            m5 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "find partner_a"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m5))
            m5_miss = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                                    "phone_number": "15551112222", "body": "find missing_xyz"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m5_miss))

            m6 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "send tpl"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m6))

            m7 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "random"})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m7))

            # Working hours: inside and outside
            bot.write({
                "use_working_hours": True,
                "work_days": str(datetime.now().weekday()),
                "work_start": 0.0,
                "work_end": 24.0,
            })
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m7))
            bot.write({"work_days": ""})
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m7))
            bot.use_working_hours = False

            # Catch-all 'any' rule and keyword handoff rule
            self.env["wacloud.bot.rule"].create({
                "bot_id": bot.id, "name": "Any", "trigger_type": "any",
                "sequence": 99, "response_type": "text", "response_text": "Catch all",
            })
            self.assertTrue(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m7))

            m8 = WaMsg.create({"account_id": self.account.id, "direction": "inbound",
                               "phone_number": "15551112222", "body": "human"})
            self.assertFalse(bot._process_inbound(self.account, self.partner_a, {"from": "15551112222"}, m8))

    def test_03_reminders_and_automation_triggers(self):
        self.env["wacloud.reminder.rule"].create({
            "name": "3 Days Overdue",
            "account_id": self.account.id,
            "days_overdue": 3,
            "template_id": self.tpl.id,
        })
        inv = self._create_invoice(
            move_type="out_invoice",
            partner_id=self.partner_a,
            invoice_date=fields.Date.today() - timedelta(days=10),
            invoice_date_due=fields.Date.today() - timedelta(days=5),
            post=True,
        )

        inv_no_phone = self._create_invoice(
            move_type="out_invoice",
            partner_id=self.partner_no_phone,
            invoice_date=fields.Date.today() - timedelta(days=10),
            invoice_date_due=fields.Date.today() - timedelta(days=5),
            post=True,
        )

        client_mock = MagicMock()
        client_mock.send_template.return_value = {"messages": [{"id": "wamid.rem1"}]}
        client_mock.send_text.return_value = {"messages": [{"id": "wamid.auto1"}]}
        client_mock.upload_media.return_value = {"id": "media_auto"}
        client_mock.send_media.return_value = {"messages": [{"id": "wamid.auto2"}]}

        with patch(CLOUD_API_CLS, return_value=client_mock):
            self.env["wacloud.reminder.rule"]._cron_send_reminders()
            self.env["wacloud.reminder.rule"]._cron_send_reminders()

        logs = self.env["wacloud.reminder.log"].search([("res_id", "=", inv.id)])
        self.assertEqual(len(logs), 1)

        # Automation rules across Sale, Invoice, Purchase, Delivery
        so_rule = self.env["wacloud.automation.rule"].create({
            "name": "SO Rule", "account_id": self.account.id, "trigger_type": "sale_order_confirm",
            "mode": "freeform", "body": "Confirmed {{object.name}} {{object.nonexistent.x}}",
            "attach_document": True,
        })
        self.env["wacloud.automation.rule"].create([
            {"name": "Inv Rule", "account_id": self.account.id, "trigger_type": "invoice_post",
             "mode": "template", "template_id": self.tpl.id, "attach_document": False},
            {"name": "PO Rule", "account_id": self.account.id, "trigger_type": "purchase_confirm",
             "mode": "freeform", "body": "PO {{object.name}}", "attach_document": False},
            {"name": "Pick Rule", "account_id": self.account.id, "trigger_type": "delivery_done",
             "mode": "freeform", "body": "Delivery {{object.name}}", "attach_document": False},
        ])

        so = self.env["sale.order"].create({
            "partner_id": self.partner_a.id,
            "order_line": [Command.create({
                "product_id": self.product_a.id,
                "product_uom_qty": 1,
                "price_unit": 100.0,
            })],
        })
        po = self.env["purchase.order"].create({
            "partner_id": self.partner_a.id,
            "order_line": [Command.create({
                "product_id": self.product_a.id,
                "product_uom_qty": 1,
                "product_uom_id": self.product_a.uom_id.id,
                "price_unit": 50.0,
            })],
        })
        picking_type = self.env["stock.picking.type"].search([
            ("code", "=", "outgoing"), ("warehouse_id.company_id", "=", self.env.company.id),
        ], limit=1)
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "partner_id": self.partner_a.id,
            "location_id": picking_type.default_location_src_id.id,
            "location_dest_id": picking_type.default_location_dest_id.id,
            "move_ids": [Command.create({
                "product_id": self.product_a.id,
                "product_uom": self.product_a.uom_id.id,
                "product_uom_qty": 1.0,
                "location_id": picking_type.default_location_src_id.id,
                "location_dest_id": picking_type.default_location_dest_id.id,
            })],
        })

        with patch(CLOUD_API_CLS, return_value=client_mock), \
                patch("odoo.addons.base.models.ir_actions_report.IrActionsReport._render_qweb_pdf",
                      return_value=(b"%PDF-1.4", "pdf")):
            so.action_confirm()
            po.button_confirm()
            picking.action_confirm()
            for move in picking.move_ids:
                move.quantity = move.product_uom_qty
                move.picked = True
            picking.with_context(skip_backorder=True).button_validate()

            inv2 = self._create_invoice(
                move_type="out_invoice",
                partner_id=self.partner_a,
            )
            inv2.action_post()

            # Edge cases: unknown model PDF, partner without phone, render error
            self.assertIsNone(so_rule._get_pdf_attachment(self.partner_a))
            self.env["wacloud.automation.rule"]._trigger_automated_message(
                "sale_order_confirm", so, self.partner_no_phone)

        with patch("odoo.addons.base.models.ir_actions_report.IrActionsReport._render_qweb_pdf",
                   side_effect=RuntimeError("wkhtmltopdf missing")):
            self.assertIsNone(so_rule._get_pdf_attachment(so))

        self.assertEqual(picking.state, "done")
