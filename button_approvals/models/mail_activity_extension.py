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
from odoo import fields, models
from odoo.exceptions import AccessError, UserError


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    button_approval_rule_id = fields.Many2one(
        'button.approval.rule', string='Approval Rule', ondelete='cascade',
        help="Set when this activity represents a pending button-approval step.")
    button_approval_approver_id = fields.Many2one(
        'button.approval.approver', string='Approval Step', ondelete='cascade',
        help="The approver step this activity is asking to sign off.")

    def _action_done(self, feedback=False, attachment_ids=None):
        """Record the approval when an approval activity is marked done.

        Every "mark done" path (``action_done``, ``action_feedback``,
        ``action_feedback_schedule_next``) funnels through this method, and it
        unlinks the activities, so the decision is recorded *before* delegating
        to super while the tags are still readable.
        """
        Rule = self.env['button.approval.rule']
        for activity in self:
            rule = activity.button_approval_rule_id
            approver = activity.button_approval_approver_id
            if not rule or not approver or not approver.user_id:
                continue
            # Approve as the assigned approver; ``set_approval`` enforces the
            # sequence and permissions and is a no-op if already recorded.
            try:
                Rule.with_user(approver.user_id).set_approval(
                    rule.id, activity.res_id, True)
            except (AccessError, UserError):
                pass
        return super()._action_done(
            feedback=feedback, attachment_ids=attachment_ids)
