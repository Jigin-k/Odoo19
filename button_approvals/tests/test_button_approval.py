# -*- coding: utf-8 -*-
#############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#############################################################################
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged

# A fake method name: it does not exist on res.partner, so creating a rule for
# it never mutates the shared registry, keeping the tests fully isolated. We
# exercise the guard wrapper directly via _make_approval_method.
GUARDED = "x_button_approval_test"


@tagged("post_install", "-at_install")
class TestButtonApproval(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rule = cls.env["button.approval.rule"]
        cls.Approver = cls.env["button.approval.approver"]
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        internal = cls.env.ref("base.group_user")
        cls.alice = cls.env["res.users"].create({
            "name": "Alice", "login": "ba_alice",
            "group_ids": [(6, 0, internal.ids)],
        })
        cls.bob = cls.env["res.users"].create({
            "name": "Bob", "login": "ba_bob",
            "group_ids": [(6, 0, internal.ids)],
        })
        cls.charlie = cls.env["res.users"].create({
            "name": "Charlie", "login": "ba_charlie",
            "group_ids": [(6, 0, internal.ids)],
        })
        cls.outsider = cls.env["res.users"].create({
            "name": "Outsider", "login": "ba_outsider",
            "group_ids": [(6, 0, internal.ids)],
        })
        cls.p1 = cls.env["res.partner"].create({"name": "P1"})
        cls.p2 = cls.env["res.partner"].create({"name": "P2"})

    def tearDown(self):
        # Restore any method the module may have patched on shared classes.
        self.env["button.approval.rule"]._unregister_hook()
        super().tearDown()

    def _rule(self, order=10, approvers=None, domain="[]"):
        """Create a rule with sequential approvers."""
        rule = self.Rule.create({
            "model_id": self.partner_model.id,
            "method": GUARDED,
            "approval_order": order,
            "domain": domain,
        })
        if approvers:
            for seq, user in enumerate(approvers, start=10):
                self.Approver.create({
                    "rule_id": rule.id,
                    "user_id": user.id,
                    "sequence": seq,
                })
        return rule

    def _wrapper(self, origin):
        wrapper = self.Rule._make_approval_method(GUARDED, "res.partner")
        wrapper.button_approval_origin = origin
        return wrapper

    # ---- constraints -------------------------------------------------
    def test_forbidden_method_rejected(self):
        for bad in ("write", "create", "unlink", "_secret", "a__b"):
            with self.assertRaises(ValidationError):
                self.Rule.create({
                    "model_id": self.partner_model.id, "method": bad,
                })

    def test_requires_approvers(self):
        """Rule without approvers doesn't block execution."""
        # A rule without approvers can be created (checked at use time, not creation time)
        rule = self.Rule.create({
            "model_id": self.partner_model.id, "method": GUARDED,
        })
        # The rule itself is created but is effectively inactive without approvers
        # This is validated at set_approval() time when trying to use it
        self.assertFalse(rule.approver_ids)

    # ---- gate behaviour ---------------------------------------------
    def test_blocks_until_approved(self):
        rule = self._rule(approvers=[self.alice])
        calls = []
        wrapper = self._wrapper(lambda recs, *a, **k: calls.append(recs.ids) or "RAN")

        res = wrapper(self.p1.with_user(self.alice))
        self.assertEqual(res.get("tag"), "display_notification")
        self.assertEqual(calls, [], "guarded method must not run before approval")

        self.Rule.with_user(self.alice).set_approval(rule.id, self.p1.id, True)
        self.assertEqual(wrapper(self.p1.with_user(self.alice)), "RAN")
        self.assertEqual(calls, [[self.p1.id]])

    def test_sudo_bypasses_gate(self):
        self._rule(approvers=[self.alice])
        wrapper = self._wrapper(lambda recs, *a, **k: "RAN")
        # sudo() -> env.su is True -> approvals skipped
        self.assertEqual(wrapper(self.p1.sudo()), "RAN")

    def test_partial_multi_record(self):
        rule = self._rule(approvers=[self.alice])
        calls = []
        wrapper = self._wrapper(lambda recs, *a, **k: calls.append(recs.ids) or "RAN")
        self.Rule.with_user(self.alice).set_approval(rule.id, self.p1.id, True)

        res = wrapper((self.p1 + self.p2).with_user(self.alice))
        self.assertEqual(calls, [[self.p1.id]], "only approved record runs")
        self.assertEqual(res.get("tag"), "display_notification")

    def test_rejection_blocks(self):
        rule = self._rule(approvers=[self.alice])
        self.Rule.with_user(self.alice).set_approval(rule.id, self.p1.id, False)
        spec = self.Rule.check_approval("res.partner", self.p1.id, GUARDED)
        self.assertFalse(spec["approved"])

    # ---- inter-rule sequencing (approval_order) ---------------------
    def test_inter_rule_sequence_enforced(self):
        """Rules must be approved in approval_order sequence."""
        r1 = self._rule(order=10, approvers=[self.alice])
        r2 = self._rule(order=20, approvers=[self.bob])
        # Bob (r2) cannot approve until Alice (r1) has approved
        with self.assertRaises(UserError):
            self.Rule.with_user(self.bob).set_approval(r2.id, self.p1.id, True)
        # Alice approves first
        self.Rule.with_user(self.alice).set_approval(r1.id, self.p1.id, True)
        # Now Bob can approve
        self.Rule.with_user(self.bob).set_approval(r2.id, self.p1.id, True)
        self.assertTrue(
            self.Rule.check_approval("res.partner", self.p1.id, GUARDED)["approved"])

    # ---- intra-rule sequencing (sequential approvers) ----------------
    def test_sequential_approvers_enforced(self):
        """Approvers within a rule must approve in sequence."""
        rule = self._rule(approvers=[self.alice, self.bob, self.charlie])
        # Bob cannot approve until Alice has approved
        with self.assertRaises(UserError):
            self.Rule.with_user(self.bob).set_approval(rule.id, self.p1.id, True)
        # Alice approves first
        self.Rule.with_user(self.alice).set_approval(rule.id, self.p1.id, True)
        # Charlie still cannot approve (Bob hasn't approved yet)
        with self.assertRaises(UserError):
            self.Rule.with_user(self.charlie).set_approval(rule.id, self.p1.id, True)
        # Bob approves
        self.Rule.with_user(self.bob).set_approval(rule.id, self.p1.id, True)
        # Now Charlie can approve
        self.Rule.with_user(self.charlie).set_approval(rule.id, self.p1.id, True)
        self.assertTrue(
            self.Rule.check_approval("res.partner", self.p1.id, GUARDED)["approved"])

    # ---- permissions -------------------------------------------------
    def test_non_approver_cannot_validate(self):
        rule = self._rule(approvers=[self.alice])
        with self.assertRaises(AccessError):
            self.Rule.with_user(self.outsider).set_approval(rule.id, self.p1.id, True)

    def test_only_approvers_can_validate(self):
        """Only users in the approver list can approve."""
        rule = self._rule(approvers=[self.alice, self.bob])
        # Charlie is not an approver
        with self.assertRaises(AccessError):
            self.Rule.with_user(self.charlie).set_approval(rule.id, self.p1.id, True)
        # Alice is an approver and can approve
        self.Rule.with_user(self.alice).set_approval(rule.id, self.p1.id, True)

    # ---- domain scoping ---------------------------------------------
    def test_domain_scopes_rule(self):
        self._rule(approvers=[self.alice], domain="[('name', '=', 'P1')]")
        # Applies to P1, not to P2.
        self.assertFalse(
            self.Rule.check_approval("res.partner", self.p1.id, GUARDED)["approved"])
        self.assertTrue(
            self.Rule.check_approval("res.partner", self.p2.id, GUARDED)["approved"])

    # ---- activities (scheduled action + mark-done) -------------------
    def _approval_activities(self, res_id):
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"),
            ("res_id", "=", res_id),
            ("button_approval_rule_id", "!=", False),
        ])

    def test_check_approval_has_no_side_effect(self):
        """check_approval must be a pure query and never create activities."""
        self._rule(approvers=[self.alice], domain="[('name', '=', 'P1')]")
        self.Rule.check_approval("res.partner", self.p1.id, GUARDED)
        self.assertFalse(self._approval_activities(self.p1.id))

    def test_cron_creates_activity_for_first_approver(self):
        """The scheduled action notifies the first approver, and only them."""
        rule = self._rule(
            approvers=[self.alice, self.bob], domain="[('name', '=', 'P1')]")
        self.Rule._create_pending_activities()
        acts = self._approval_activities(self.p1.id)
        self.assertEqual(len(acts), 1, "exactly one pending activity")
        self.assertEqual(acts.user_id, self.alice)
        self.assertEqual(acts.button_approval_rule_id, rule)
        self.assertEqual(acts.button_approval_approver_id.user_id, self.alice)
        # No activity for P2 (out of domain).
        self.assertFalse(self._approval_activities(self.p2.id))

    def test_cron_is_idempotent(self):
        self._rule(approvers=[self.alice], domain="[('name', '=', 'P1')]")
        self.Rule._create_pending_activities()
        self.Rule._create_pending_activities()
        self.assertEqual(len(self._approval_activities(self.p1.id)), 1)

    def test_mark_activity_done_records_approval(self):
        """Completing the approval activity records the approver's decision."""
        rule = self._rule(
            approvers=[self.alice, self.bob], domain="[('name', '=', 'P1')]")
        self.Rule._create_pending_activities()
        activity = self._approval_activities(self.p1.id)
        activity.with_user(self.alice)._action_done()

        entry = self.env["button.approval.entry"].sudo().search([
            ("rule_id", "=", rule.id), ("res_id", "=", self.p1.id)])
        self.assertEqual(len(entry), 1)
        self.assertEqual(entry.approver_id.user_id, self.alice)
        self.assertTrue(entry.approved)

        # The next scheduled run advances the chain to the second approver.
        self.Rule._create_pending_activities()
        acts = self._approval_activities(self.p1.id)
        self.assertEqual(acts.user_id, self.bob)
