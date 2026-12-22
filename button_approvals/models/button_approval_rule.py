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
import ast
import logging
from collections import defaultdict

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)

# Methods that must never be gated: mutating primitives and any private helper.
FORBIDDEN_METHODS = ('create', 'write', 'unlink')


class ButtonApprovalRule(models.Model):
    """Defines that a given object-button method on a model requires approval.

    Rules with the same (model, method) form an ordered, sequential chain:
    the guarded method only runs for a record once every applicable rule has an
    approving :class:`button.approval.entry`. Enforcement is applied at the ORM
    level by patching the target method in ``_register_hook``.
    """
    _name = 'button.approval.rule'
    _description = 'Button Approval Rule'
    _order = 'model_name, approval_order, id'

    name = fields.Char(string='Label')
    active = fields.Boolean(default=True)
    model_id = fields.Many2one(
        'ir.model', string='Model', required=True, ondelete='cascade',
        help="Model whose button method should require approval.")
    model_name = fields.Char(
        related='model_id.model', string='Model Name', store=True, index=True)
    method = fields.Char(
        string='Method', required=True,
        help="Technical name of the object-type button method to guard "
             "(e.g. action_confirm).")
    approval_order = fields.Integer(
        string='Approval Order', default=10,
        help="Rules sharing the same model and method are approved in ascending "
             "order. A step can only be approved once every lower-order step is.")
    approver_ids = fields.One2many(
        'button.approval.approver', 'rule_id', string='Sequential Approvers',
        help="Approvers in sequence; each must approve in order before the next can.")
    domain = fields.Char(
        string='Applicable On', default='[]',
        help="Optional domain; the rule only applies to records matching it.")
    message = fields.Char(
        string='Notification',
        help="Optional text shown to the user when the action is blocked.")
    company_id = fields.Many2one(
        'res.company', string='Company',
        default=lambda self: self.env.company)
    entry_ids = fields.One2many(
        'button.approval.entry', 'rule_id', string='Entries')

    _sql_constraints = [
        ('positive_order', 'CHECK(approval_order >= 0)',
         'The approval order must be positive.'),
    ]

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains('method', 'model_id')
    def _check_method(self):
        for rule in self:
            method = (rule.method or '').strip()
            if not method:
                raise ValidationError(_("A method name is required."))
            if method.startswith('_') or '__' in method:
                raise ValidationError(_("Private methods cannot be guarded."))
            if method in FORBIDDEN_METHODS:
                raise ValidationError(_(
                    "The 'create', 'write' and 'unlink' methods cannot be "
                    "guarded."))
            # A missing method is only a warning: it may be contributed by a
            # module that is not loaded yet at constraint-evaluation time.
            Model = self.env.get(rule.model_name)
            if Model is not None and not callable(getattr(Model, method, None)):
                _logger.warning(
                    "Button approval rule targets %s.%s, which is not a known "
                    "method on that model.", rule.model_name, method)


    @api.constrains('domain', 'model_id')
    def _check_domain(self):
        for rule in self:
            try:
                domain = ast.literal_eval(rule.domain or '[]')
                self.env[rule.model_name].search_count(domain, limit=1)
            except Exception as err:
                raise ValidationError(_("Invalid domain: %s", err))

    # ------------------------------------------------------------------
    # Rule resolution helpers
    # ------------------------------------------------------------------
    @api.model
    def _applicable_rules(self, model_name, res_id, method_name):
        """Active rules for (model, method) whose domain matches the record,
        ordered by approval_order."""
        rules = self.sudo().search([
            ('model_name', '=', model_name),
            ('method', '=', method_name),
        ])
        if not rules or not res_id:
            return rules
        record = self.env[model_name].browse(res_id).exists()
        if not record:
            return rules
        matching = rules.browse()
        for rule in rules:
            domain = ast.literal_eval(rule.domain or '[]')
            if not domain or record.sudo().filtered_domain(domain):
                matching |= rule
        return matching

    def _user_can_validate(self):
        """Whether the current user is in this rule's sequential approvers."""
        self.ensure_one()
        user = self.env.user
        return bool(self.sudo().approver_ids.filtered(lambda a: a.user_id == user))

    def _get_approver_for_user(self):
        """Get the button.approval.approver record for the current user on this rule."""
        self.ensure_one()
        user = self.env.user
        approver = self.sudo().approver_ids.filtered(lambda a: a.user_id == user)
        return approver[0] if approver else None

    def _get_next_approver(self, res_id):
        """Find the next approver in sequence who hasn't approved yet."""
        self.ensure_one()
        Entry = self.env['button.approval.entry'].sudo()
        for approver in self.approver_ids.sorted('sequence'):
            if not Entry.search_count([
                    ('rule_id', '=', self.id), ('approver_id', '=', approver.id),
                    ('res_id', '=', res_id), ('approved', '=', True)]):
                return approver
        return None

    def _ensure_activity_for_approver(self, approver, res_id):
        """Create activity for approver if one doesn't already exist."""
        self.ensure_one()
        if not approver or not approver.user_id:
            return None
        model_name = self.model_name
        record = self.env[model_name].browse(res_id).exists()
        if not record:
            return None
        Activity = self.env['mail.activity'].sudo()
        # Match on the rule/approver tags so this is unambiguous and idempotent.
        existing = Activity.search([
            ('res_id', '=', res_id),
            ('button_approval_rule_id', '=', self.id),
            ('button_approval_approver_id', '=', approver.id),
        ], limit=1)
        if existing:
            return existing
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        return Activity.create({
            'res_model': model_name,
            'res_model_id': self.model_id.id,
            'res_id': res_id,
            'user_id': approver.user_id.id,
            'activity_type_id': activity_type.id if activity_type else None,
            'summary': _('Approval required: %s', self.name or self.method),
            'note': _('Please approve this action to proceed.'),
            'button_approval_rule_id': self.id,
            'button_approval_approver_id': approver.id,
        })


    def _post_approval_message(self, res_id, approver, approved):
        """Log approval/rejection to record's chatter."""
        model_name = self.model_name
        record = self.env[model_name].browse(res_id).exists()
        if not record:
            return
        status = _("approved") if approved else _("rejected")
        message = _("%s %s by %s for rule: %s") % (
            self.method, status, approver.user_id.display_name,
            self.name or self.method)
        # System-generated audit line: post as sudo (attributed to the approver)
        # so it never fails when the approver lacks message-create rights on the
        # target record, which would otherwise roll back the whole approval.
        record.sudo().message_post(
            body=message, message_type='comment',
            author_id=approver.user_id.partner_id.id)

    # ------------------------------------------------------------------
    # Core approval API (called from the patched method and the client)
    # ------------------------------------------------------------------
    @api.model
    def check_approval(self, model_name, res_id, method_name):
        """Return whether ``method_name`` may run on record ``res_id``.

        For each applicable rule, all sequential approvers must have approved.
        This is a pure query with no side effects; use
        :meth:`_ensure_pending_activity` to notify the next approver.

        :return: ``{'approved': bool, 'rules': [...], 'entries': [...]}``
        """
        rules = self._applicable_rules(model_name, res_id, method_name)
        Entry = self.env['button.approval.entry'].sudo()
        entries = Entry.search([
            ('rule_id', 'in', rules.ids), ('res_id', '=', res_id)])
        rule, approver = self._next_pending_step(rules, entries, res_id)
        return {
            'approved': not approver,
            'rules': rules.ids,
            'entries': entries.ids,
        }

    @api.model
    def _next_pending_step(self, rules, entries, res_id):
        """Return the ``(rule, approver)`` awaiting approval next in the chain.

        Walks ``rules`` (already ordered by ``approval_order``) and, within each,
        its approvers by sequence, returning the first step without an approving
        entry. Returns empty recordsets when every step is approved.
        """
        entry_by_rule_approver = {(e.rule_id.id, e.approver_id.id): e
                                   for e in entries}
        for rule in rules:
            for approver in rule.approver_ids.sorted('sequence'):
                entry = entry_by_rule_approver.get((rule.id, approver.id))
                if not entry or not entry.approved:
                    return rule, approver
        return self.browse(), self.env['button.approval.approver']

    @api.model
    def _ensure_pending_activity(self, model_name, res_id, method_name):
        """Ensure an activity exists for the approver who must act next.

        Single explicit entry point for notifying approvers, shared by the
        scheduled action and the blocked-button path. Returns the activity, or
        ``None`` when the record is already fully approved.
        """
        rules = self._applicable_rules(model_name, res_id, method_name)
        Entry = self.env['button.approval.entry'].sudo()
        entries = Entry.search([
            ('rule_id', 'in', rules.ids), ('res_id', '=', res_id)])
        rule, approver = self._next_pending_step(rules, entries, res_id)
        if not approver:
            return None
        return rule._ensure_activity_for_approver(approver, res_id)

    @api.model
    def get_approval_rule_models(self):
        """Distinct model names that currently have at least one active rule.

        Used by the web client to decide which buttons need an approval widget.
        """
        rows = self.sudo().search_read([], ['model_name'])
        return sorted({row['model_name'] for row in rows})

    @api.model
    def get_approval_spec(self, model_name, method_name, res_id):
        """Full approval state for one button, for the web client widget."""
        rules = self._applicable_rules(model_name, res_id, method_name)
        Entry = self.env['button.approval.entry'].sudo()
        entries = Entry.search([
            ('rule_id', 'in', rules.ids), ('res_id', '=', res_id)])
        entry_by_rule_approver = {(e.rule_id.id, e.approver_id.id): e
                                   for e in entries}
        approved_rule_orders = set()
        for rule in rules:
            all_approved = all(
                entry_by_rule_approver.get((rule.id, a.id))
                and entry_by_rule_approver[(rule.id, a.id)].approved
                for a in rule.approver_ids)
            if all_approved:
                approved_rule_orders.add(rule.approval_order)

        specs = []
        current_user = self.env.user
        for rule in rules:
            # A rule is actionable only once every lower-order rule step is approved.
            pending_lower = any(
                other.approval_order < rule.approval_order
                and other.approval_order not in approved_rule_orders
                for other in rules)

            # Build approver steps within this rule
            approver_steps = []
            for approver in rule.approver_ids.sorted('sequence'):
                entry = entry_by_rule_approver.get((rule.id, approver.id))
                # Check if all prior approvers have approved
                prior_approvers = rule.approver_ids.filtered(
                    lambda a: a.sequence < approver.sequence)
                all_prior_approved = all(
                    entry_by_rule_approver.get((rule.id, p.id))
                    and entry_by_rule_approver[(rule.id, p.id)].approved
                    for p in prior_approvers)
                is_current_user = approver.user_id == current_user
                can_validate = (
                    is_current_user
                    and not pending_lower
                    and not entry
                    and all_prior_approved)
                approver_steps.append({
                    'id': approver.id,
                    'user': approver.user_id.display_name,
                    'sequence': approver.sequence,
                    'decided': bool(entry),
                    'approved': bool(entry and entry.approved),
                    'rejected': bool(entry and not entry.approved),
                    'can_validate': can_validate,
                    'is_current_user': is_current_user,
                })

            specs.append({
                'id': rule.id,
                'label': rule.name or rule.method,
                'approval_order': rule.approval_order,
                'message': rule.message or False,
                'blocked_by_sequence': pending_lower,
                'approvers': approver_steps,
            })
        return {
            'model': model_name,
            'method': method_name,
            'res_id': res_id,
            'approved': all(
                entry_by_rule_approver.get((r.id, a.id))
                and entry_by_rule_approver[(r.id, a.id)].approved
                for r in rules for a in r.approver_ids),
            'rules': specs,
        }

    @api.model
    def set_approval(self, rule_id, res_id, approved):
        """Record the current user's approve/reject decision for a rule.

        The user must be in the rule's sequential approvers and must be at the
        next position in the sequence (all prior approvers must have already
        approved).
        """
        rule = self.browse(rule_id).exists()
        if not rule:
            raise UserError(_("This approval rule no longer exists."))
        if not rule._user_can_validate():
            raise AccessError(_("You are not allowed to approve this step."))

        approver = rule._get_approver_for_user()
        if not approver:
            raise AccessError(_("You are not an approver for this step."))

        rule._check_sequence(res_id, approver.id)

        Entry = self.env['button.approval.entry'].sudo()
        if Entry.search_count([
                ('rule_id', '=', rule_id), ('approver_id', '=', approver.id),
                ('res_id', '=', res_id)]):
            raise UserError(_(
                "A decision has already been recorded for this approver on this step."))
        entry = Entry.create({
            'rule_id': rule_id,
            'approver_id': approver.id,
            'res_id': res_id,
            'user_id': self.env.uid,
            'approved': bool(approved),
        })
        rule._post_approval_message(res_id, approver, approved)
        return True

    @api.model
    def delete_approval(self, rule_id, res_id, approver_id):
        """Let an approver retract their own decision (if no later steps rely on it).

        For inter-rule sequencing: forbid retracting if a higher-order rule has
        been approved.
        For intra-rule sequencing: forbid retracting if a later approver in the
        same rule has already approved.
        """
        rule = self.browse(rule_id).exists()
        if not rule:
            return True

        entry = self.env['button.approval.entry'].sudo().search([
            ('rule_id', '=', rule_id), ('approver_id', '=', approver_id),
            ('res_id', '=', res_id)])
        if not entry:
            return True

        if entry.user_id != self.env.user and not self.env.user.has_group(
                'button_approvals.group_button_approval_manager'):
            raise AccessError(_("You can only retract your own decision."))

        # Forbid retracting if higher-order rules have already been approved.
        higher_rules = self._applicable_rules(
            rule.model_name, res_id, rule.method).filtered(
            lambda r: r.approval_order > rule.approval_order)
        if higher_rules:
            Entry = self.env['button.approval.entry'].sudo()
            if Entry.search_count([
                    ('rule_id', 'in', higher_rules.ids), ('res_id', '=', res_id),
                    ('approved', '=', True)]):
                raise UserError(_(
                    "A later approval step has already been completed; retract it "
                    "first."))

        # Forbid retracting if later approvers in the same rule have already approved.
        approver = self.env['button.approval.approver'].browse(approver_id)
        if approver:
            later_approvers = rule.approver_ids.filtered(
                lambda a: a.sequence > approver.sequence)
            if later_approvers:
                Entry = self.env['button.approval.entry'].sudo()
                if Entry.search_count([
                        ('rule_id', '=', rule_id),
                        ('approver_id', 'in', later_approvers.ids),
                        ('res_id', '=', res_id), ('approved', '=', True)]):
                    raise UserError(_(
                        "A later approver in this chain has already approved; "
                        "retract their approval first."))

        entry.unlink()
        return True

    def _check_sequence(self, res_id, approver_id):
        """Ensure all prior approvers in sequence have approved this record.

        For inter-rule sequencing, also check that all lower-order rules are
        fully approved before this rule can be approved.
        """
        self.ensure_one()

        # Check inter-rule sequencing: lower-order rules must be fully approved.
        lower_rules = self._applicable_rules(
            self.model_name, res_id, self.method).filtered(
            lambda r: r.approval_order < self.approval_order)
        if lower_rules:
            Entry = self.env['button.approval.entry'].sudo()
            for rule in lower_rules:
                for approver in rule.approver_ids:
                    if not Entry.search_count([
                            ('rule_id', '=', rule.id), ('approver_id', '=', approver.id),
                            ('res_id', '=', res_id), ('approved', '=', True)]):
                        raise UserError(_(
                            "Earlier approval steps must be completed first."))

        # Check intra-rule sequencing: all prior approvers must have approved.
        approver = self.approver_ids.browse(approver_id)
        if not approver:
            raise UserError(_("Invalid approver."))
        prior_approvers = self.approver_ids.filtered(
            lambda a: a.sequence < approver.sequence)
        if prior_approvers:
            Entry = self.env['button.approval.entry'].sudo()
            for prior in prior_approvers:
                if not Entry.search_count([
                        ('rule_id', '=', self.id), ('approver_id', '=', prior.id),
                        ('res_id', '=', res_id), ('approved', '=', True)]):
                    raise UserError(_(
                        "Prior approval steps in this chain must be completed first."))

    # ------------------------------------------------------------------
    # Blocked-action feedback
    # ------------------------------------------------------------------
    @api.model
    def _approval_missing_action(self, blocked_records, method_name):
        """Client notification returned when a guarded call is blocked."""
        rules = self.sudo().search([
            ('model_name', '=', blocked_records._name),
            ('method', '=', method_name)], limit=1)
        message = rules.message or _("An approval is missing to proceed.")
        if len(blocked_records) > 1:
            message = _(
                "Some records were skipped because approvals are missing: %s",
                ', '.join(blocked_records.mapped('display_name')))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Approval required"),
                'message': message,
                'type': 'warning',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    # ------------------------------------------------------------------
    # Registry patching (server-side enforcement)
    # ------------------------------------------------------------------
    def _make_approval_method(self, method_name, model_name):
        """Build the wrapper that guards ``model_name.method_name``."""

        def approval_method(records, *args, **kwargs):
            env = records.env
            if env.su:
                # Never gate sudoed flows (payment callbacks, crons, ...).
                return approval_method.button_approval_origin(
                    records, *args, **kwargs)
            Rule = env['button.approval.rule']
            approved = records.browse()
            for record in records:
                if Rule.check_approval(model_name, record.id, method_name)['approved']:
                    approved |= record
            if approved == records:
                return approval_method.button_approval_origin(
                    records, *args, **kwargs)
            _logger.info(
                "Button approval blocked %s.%s on %s",
                model_name, method_name, (records - approved).ids)
            result = None
            if approved:
                result = approval_method.button_approval_origin(
                    approved, *args, **kwargs)
            blocked = records - approved
            return Rule._approval_missing_action(blocked, method_name) or result

        return approval_method

    def _patch_method(self, patched, model_name, method_name):
        if method_name.startswith('_') or '__' in method_name:
            return
        if method_name in FORBIDDEN_METHODS:
            return
        if model_name in patched[method_name]:
            return
        if model_name not in self.env.registry:
            return
        ModelClass = self.env.registry[model_name]
        origin = getattr(ModelClass, method_name, None)
        if not callable(origin):
            return
        if getattr(origin, 'button_approval_origin', None):
            return  # already patched in this registry
        patched[method_name].add(model_name)
        wrapper = self._make_approval_method(method_name, model_name)
        wrapper.button_approval_origin = origin
        setattr(ModelClass, method_name, wrapper)

    def _register_hook(self):
        """Patch every guarded method once the registry is built."""
        super()._register_hook()
        patched = defaultdict(set)
        for rule in self.sudo().search([]):
            if self.env.get(rule.model_name) is not None:
                self._patch_method(patched, rule.model_name, rule.method)

    def _unregister_hook(self):
        """Restore every method previously patched by this module."""
        for ModelClass in self.env.registry.values():
            for attr, func in list(ModelClass.__dict__.items()):
                origin = getattr(func, 'button_approval_origin', None)
                if origin is not None:
                    setattr(ModelClass, attr, origin)

    def _update_registry(self):
        if self.env.registry.ready:
            self._unregister_hook()
            self._register_hook()
            self.env.registry.registry_invalidated = True

    def action_create_pending_activities(self):
        """Button action: Create pending activities for this rule."""
        self._create_pending_activities()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Activities Created'),
                'message': _('Pending approval activities have been created.'),
                'type': 'success',
                'sticky': False,
            },
        }

    @api.model
    def _create_pending_activities(self):
        """Scheduled action: notify the next approver of records awaiting approval.

        For every active rule, walks the records matching its domain and ensures
        an activity exists for whoever must act next in the approval chain (the
        first approver initially, then the following approvers as earlier steps
        are signed off). Fully approved records are skipped; activity creation is
        idempotent, so records that already have their pending activity are left
        untouched.
        """
        _logger.info("Starting scheduled pending approval activities creation")
        rules = self.sudo().search([('active', '=', True)])

        activities_ensured = 0
        rules_processed = 0

        for rule in rules:
            if not rule.approver_ids:
                _logger.debug(
                    "Skipping rule %s (%s.%s): no approvers configured",
                    rule.id, rule.model_name, rule.method)
                continue

            Model = self.env.get(rule.model_name)
            # ``env.get`` returns an (empty) recordset for a valid model and
            # ``None`` only when the model does not exist. An empty recordset is
            # falsy, so test against ``None`` explicitly here.
            if Model is None:
                _logger.warning(
                    "Skipping rule %s: model '%s' not found",
                    rule.id, rule.model_name)
                continue

            try:
                domain = ast.literal_eval(rule.domain or '[]')
            except Exception as e:
                _logger.error(
                    "Skipping rule %s: invalid domain '%s': %s",
                    rule.id, rule.domain, e)
                continue

            applicable_records = Model.sudo().search(domain)
            _logger.debug(
                "Rule %s (%s.%s) found %d applicable records",
                rule.id, rule.model_name, rule.method, len(applicable_records))
            rules_processed += 1

            for record in applicable_records:
                activity = rule._ensure_pending_activity(
                    rule.model_name, record.id, rule.method)
                if activity:
                    activities_ensured += 1
                    _logger.debug(
                        "Ensured approval activity %s for rule %s, record "
                        "%s#%s, approver %s",
                        activity.id, rule.id, record._name, record.id,
                        activity.user_id.login)

        _logger.info(
            "Completed pending approval activities creation: "
            "%d rules processed, %d activities ensured",
            rules_processed, activities_ensured)

    # ------------------------------------------------------------------
    # CRUD -> keep the registry patches in sync with the rules
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        self._update_registry()
        return rules

    def write(self, vals):
        res = super().write(vals)
        self._update_registry()
        return res

    def unlink(self):
        res = super().unlink()
        self._update_registry()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_entries(self):
        if self.entry_ids:
            raise UserError(_(
                "Archive this rule instead of deleting it: approval decisions "
                "have already been recorded against it."))
