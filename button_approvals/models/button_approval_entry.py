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
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
from odoo import api, fields, models


class ButtonApprovalEntry(models.Model):
    """A single approval/rejection decision taken by a user for one rule on one
    record. There can be at most one entry per (rule, record)."""
    _name = 'button.approval.entry'
    _description = 'Button Approval Entry'
    _order = 'create_date desc, id desc'

    rule_id = fields.Many2one(
        'button.approval.rule', string='Approval Rule', required=True,
        ondelete='cascade', index=True)
    approver_id = fields.Many2one(
        'button.approval.approver', string='Approver', required=True,
        ondelete='cascade', index=True,
        help="The approver in the sequence who made this decision.")
    model_name = fields.Char(
        string='Model', related='rule_id.model_name', store=True, index=True)
    method = fields.Char(
        string='Method', related='rule_id.method', store=True)
    res_id = fields.Integer(string='Record ID', required=True, index=True)
    user_id = fields.Many2one(
        'res.users', string='Decided By', required=True, index=True,
        default=lambda self: self.env.user)
    approved = fields.Boolean(
        string='Approved',
        help="Checked when the step was approved, unchecked when rejected.")
    activity_id = fields.Many2one(
        'mail.activity', string='Activity', ondelete='cascade',
        help="Linked activity notification for this approval step.")

    _sql_constraints = [
        ('unique_rule_approver_record', 'unique(rule_id, approver_id, res_id)',
         'A decision has already been recorded for this approver on this rule/record.'),
    ]

    @api.depends('rule_id', 'approver_id', 'res_id')
    def _compute_display_name(self):
        for entry in self:
            entry.display_name = '%s / %s#%s / %s' % (
                entry.rule_id.display_name, entry.model_name or '', entry.res_id,
                entry.approver_id.user_id.display_name)
