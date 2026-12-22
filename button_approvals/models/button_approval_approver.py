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


class ButtonApprovalApprover(models.Model):
    """Sequential approvers for a button approval rule.

    Each approver in sequence must approve before the next can, forming a strict
    linear chain.
    """
    _name = 'button.approval.approver'
    _description = 'Button Approval Approver'
    _order = 'rule_id, sequence, id'

    rule_id = fields.Many2one(
        'button.approval.rule', string='Approval Rule', required=True,
        ondelete='cascade', index=True)
    user_id = fields.Many2one(
        'res.users', string='User', required=True, ondelete='cascade',
        index=True)
    sequence = fields.Integer(
        string='Sequence', default=10,
        help="Position in the approval chain. Lower numbers approve first.")

    _sql_constraints = [
        ('unique_rule_user', 'unique(rule_id, user_id)',
         'Each user can appear only once per rule.'),
    ]

    def _compute_display_name(self):
        for approver in self:
            approver.display_name = f"{approver.sequence}. {approver.user_id.display_name}"
