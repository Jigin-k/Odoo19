import json
import logging
import time

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..engine import diff as diff_engine
from ..engine import provenance

_logger = logging.getLogger(__name__)

STATES = [
    ("draft", "Draft"),
    ("previewed", "Previewed"),
    ("applied", "Applied"),
    ("reverted", "Reverted"),
    ("failed", "Failed"),
]

RISK_LEVELS = [
    ("low", "Low"), ("medium", "Medium"), ("high", "High"), ("critical", "Critical"),
]

REVERSIBILITY = {
    ("account.move", "post"): False,
    ("account.move", "action_post"): False,
    ("account.move", "button_draft"): True,
    ("account.payment", "action_post"): False,
    ("stock.picking", "button_validate"): False,
    ("stock.move", "_action_done"): False,
    ("mail.thread", "message_post"): False,
    ("sale.order", "action_confirm"): "partial",
    ("sale.order", "action_cancel"): True,
}

TOOL_MODEL = {
    "quote_create": "sale.order", "quote_confirm": "sale.order", "quote_send": "sale.order",
    "invoice_from_order": "account.move", "invoice_post": "account.move",
    "payment_register": "account.payment", "picking_validate": "stock.picking",
    "lead_create": "crm.lead", "lead_qualify": "crm.lead",
    "post_message": None,
}

TOOL_TRIGGER = {
    "quote_confirm": "action_confirm", "invoice_post": "action_post",
    "picking_validate": "button_validate", "payment_register": "action_post",
    "quote_send": "message_post", "post_message": "message_post",
}

_SNAP_SKIP = {"write_date", "write_uid", "__last_update", "access_token",
              "message_ids", "activity_ids", "message_follower_ids",
              "message_partner_ids", "message_main_attachment_id"}
_SNAP_SKIP_PREFIX = ("message_", "activity_")

_SALIENT = {
    "name", "display_name", "partner_id", "partner_name", "user_id", "team_id",
    "state", "stage_id", "type", "email_from", "phone", "date_order",
    "validity_date", "amount_total", "amount_untaxed", "expected_revenue",
    "product_id", "product_uom_qty", "price_unit", "price_subtotal",
    "description", "summary", "date_deadline", "move_type", "ref", "payment_state",
}

_PROVISIONAL_ON_CREATE = ("name", "display_name", "ref", "number")

_R = provenance.RISK_ORDER


class McpChangeset(models.Model):
    _name = "mcp.changeset"
    _description = "MCP Change-set"
    _order = "create_date desc"
    _rec_name = "summary"

    summary = fields.Char(readonly=True, help="One human sentence: what changed.")
    state = fields.Selection(STATES, default="draft", required=True, index=True, readonly=True)
    company_id = fields.Many2one(
        "res.company", readonly=True, default=lambda self: self.env.company)

    tool_name = fields.Char(readonly=True, index=True)
    surface = fields.Selection(
        [("mcp", "MCP client"), ("copilot", "Copilot"), ("agent", "Scheduled agent")],
        readonly=True)
    key_id = fields.Integer(
        string="API key", readonly=True, index=True,
        help="id of the mcp.key that made this change-set (not a foreign key).")
    key_name = fields.Char(
        string="API key name", compute="_compute_key_name",
        help="Name of the mcp.key in key_id, resolved on read.")
    agent_ref = fields.Char(readonly=True, help="pyb.ai.agent name, when the Copilot/agent made it.")
    user_id = fields.Many2one(
        "res.users", readonly=True, default=lambda self: self.env.user,
        help="Who the write ran as.")

    risk = fields.Selection(RISK_LEVELS, readonly=True,
                            help="The per-call effective risk that was resolved (plan 5.6).")
    reversible = fields.Selection(
        [("yes", "Yes"), ("partial", "Partial"), ("no", "No")], readonly=True,
        help="Computed before execution from the reversibility rule table.")
    revert_reason = fields.Char(readonly=True)
    decision = fields.Char(readonly=True, help="allow / approval_required / refused, as resolved.")
    decision_reason = fields.Char(readonly=True)
    preview_note = fields.Text(readonly=True)
    taint_source = fields.Char(
        readonly=True,
        help="When the thread was tainted: the record/field that introduced the untrusted content.")

    line_ids = fields.One2many("mcp.changeset.line", "changeset_id", string="Lines", readonly=True)
    line_count = fields.Integer(compute="_compute_line_count")

    payload = fields.Json(readonly=True, help="The tool arguments, for replay on approval.")
    arguments_text = fields.Text(
        string="Call arguments", compute="_compute_arguments_text",
        help="The tool arguments this change-set ran / will replay, pretty-printed.")
    duration_ms = fields.Integer(readonly=True)

    revert_of_id = fields.Many2one(
        "mcp.changeset", readonly=True, ondelete="set null",
        help="Set when this change-set is the inverse of another (Undo writes "
             "its own change-set).")
    reverted_by_id = fields.Many2one("mcp.changeset", readonly=True, ondelete="set null")

    log_id = fields.Many2one("mcp.log", readonly=True, ondelete="set null")

    @api.depends("line_ids")
    def _compute_line_count(self):
        for cs in self:
            cs.line_count = len(cs.line_ids)

    @api.depends("key_id")
    def _compute_key_name(self):
        wanted = [cs.key_id for cs in self if cs.key_id]
        names = {}
        if wanted:
            keys = self.env["mcp.key"].sudo().browse(wanted).exists()
            names = {key.id: key.name for key in keys}
        for cs in self:
            cs.key_name = names.get(cs.key_id, False)

    @api.depends("payload")
    def _compute_arguments_text(self):
        for cs in self:
            args = (cs.payload or {}).get("arguments")
            cs.arguments_text = (
                json.dumps(args, indent=2, sort_keys=True, default=str) if args else False)

    @api.model
    def _pyb_call_synopsis(self, tool_name, arguments):
        a = arguments or {}
        if tool_name == "module_manage":
            return "%s module '%s'" % (a.get("action") or "manage", a.get("name") or "?")
        if a.get("model"):
            return "%s on %s" % (tool_name, a["model"])
        return tool_name

    @api.model
    def _assess_reversibility(self, tool_name, meta, arguments):
        meta = meta or {}
        arguments = arguments or {}
        model = TOOL_MODEL.get(tool_name, arguments.get("model"))
        if tool_name in TOOL_MODEL and model is None:
            model = arguments.get("model")
        trigger = TOOL_TRIGGER.get(tool_name)
        if tool_name == "call_method":
            trigger = arguments.get("method")

        if tool_name == "delete_records":
            return "yes", ""
        if meta.get("crud") == "create" or tool_name == "create_records":
            return "yes", ""
        if meta.get("has_side_effects"):
            return "no", ("%s has effects that leave the transaction (mail / filestore / "
                          "outbound call) and cannot be rolled back" % tool_name)
        if trigger and model:
            rule = REVERSIBILITY.get((model, trigger))
            if rule is False:
                reason = "%s.%s cannot be undone" % (model, trigger)
                if (model, trigger) in (("account.move", "post"), ("account.move", "action_post")):
                    reason += " - post a credit note instead"
                return "no", reason
            if rule == "partial":
                return "partial", ("%s.%s is only reversible until a downstream document "
                                   "exists (delivery, invoice)" % (model, trigger))
            if rule is True:
                return "yes", ""
            if model.split(".")[0] in ("account", "stock"):
                return "no", ("%s.%s on a %s document is treated as irreversible"
                              % (model, trigger, model.split(".")[0]))
        return "yes", ""

    def _layer_decision(self, base_decision, base_reason, reversible, rev_reason,
                        effective_risk, policy, taint):
        if taint is not None and taint.tainted:
            src = self._taint_source_str(taint)
            if reversible != "yes":
                return "refused", ("this thread has read untrusted content (%s); irreversible "
                                   "operations are refused, not approved" % src)
            if base_decision == "refused":
                return "refused", base_reason
            if base_decision != "allow" or _R.get(effective_risk, 0) > _R["low"]:
                return "approval_required", ("this thread has read untrusted content (%s); the "
                                             "risk ceiling is 'low' and this call resolves to '%s'"
                                             % (src, effective_risk))
            return "allow", ""

        if base_decision == "refused":
            return "refused", base_reason
        if reversible == "no":
            if not policy.allow_irreversible:
                return "refused", ((rev_reason or base_reason or "irreversible operation")
                                   + " - refused under the current policy (enable "
                                     "'Allow irreversible' to permit it with approval)")
            return "approval_required", ((rev_reason or "irreversible operation")
                                         + " - permitted by policy, confirm to proceed")
        if reversible == "partial":
            if not policy.allow_irreversible:
                return "approval_required", ((rev_reason or "partially reversible operation")
                                             + " - needs approval unless 'Allow irreversible' is set")
            return ("allow", "") if base_decision == "allow" else ("approval_required", base_reason)
        return base_decision, base_reason

    @staticmethod
    def _taint_source_str(taint):
        if taint and taint.sources:
            s = taint.sources[-1]
            field = s.get("field")
            return "%s#%s%s" % (s.get("res_model"), s.get("res_id"),
                                " field '%s'" % field if field else "")
        return "an earlier untrusted read in this session"

    @api.model
    def run(self, *, tool_name, meta, surface, callable_, arguments, decision, reason,
            effective_risk, policy, key=None, agent=None, user=None, taint=None):
        user = user or self.env.user
        meta = meta or {}
        arguments = arguments or {}
        reversible, rev_reason = self._assess_reversibility(tool_name, meta, arguments)
        final_decision, final_reason = self._layer_decision(
            decision, reason, reversible, rev_reason, effective_risk, policy, taint)

        header = self.sudo().create({
            "tool_name": tool_name,
            "surface": surface,
            "key_id": key.id if key else 0,
            "agent_ref": agent if isinstance(agent, str) else getattr(agent, "name", False),
            "user_id": user.id,
            "risk": effective_risk,
            "reversible": reversible,
            "revert_reason": (rev_reason or False),
            "decision": final_decision,
            "decision_reason": final_reason or False,
            "taint_source": self._taint_source_str(taint) if (taint and taint.tainted) else False,
            "payload": {"arguments": self._safe_json(arguments)},
            "state": "draft",
        })

        if final_decision == "refused":
            header.write({"state": "failed", "summary": "Refused - %s" % final_reason})
            return {"status": "refused", "reason": final_reason, "changeset_id": header.id,
                    "risk": effective_risk, "reversible": reversible}

        commit = final_decision == "allow"

        if meta.get("has_side_effects") and not commit:
            header.write({
                "state": "previewed",
                "summary": self._pyb_call_synopsis(tool_name, arguments),
                "preview_note": ("This tool has effects that leave the transaction (mail, "
                                 "filestore, outbound calls); it cannot be previewed. Approve "
                                 "to run it for real."),
            })
            return {"status": "preview_unavailable",
                    "reason": final_reason or "this tool cannot be previewed",
                    "changeset_id": header.id, "approve_url": header._approve_url(),
                    "risk": effective_risk, "reversible": reversible}

        try:
            outcome, line_data, side = self._pyb_execute(
                header, callable_, arguments, meta, dry_run=not commit)
        except Exception as exc:
            header.write({"state": "failed", "summary": ("Failed - %s" % exc)[:250]})
            raise

        header._write_lines(line_data)
        notes = []
        if side and not commit:
            notes.append("Side-effecting rows (mail / attachment) were detected during "
                         "the preview and rolled back with everything else.")
        if not commit and self._pyb_sequence_backed_models(
                {ld["res_model"] for ld in line_data if ld["op"] == "create"}):
            notes.append("The reference number in this preview is provisional. Odoo draws "
                         "the final number from the record's sequence only when the change "
                         "is applied, so the committed record will carry a later number and "
                         "this preview leaves a gap in the sequence.")
        header.write({
            "summary": (diff_engine.summarise(line_data) if line_data
                        else self._pyb_call_synopsis(tool_name, arguments)),
            "duration_ms": outcome.get("_duration_ms", 0),
            "preview_note": "\n".join(notes) or header.preview_note,
        })

        if not commit:
            header.write({"state": "previewed"})
            return {"status": "approval_required", "reason": final_reason,
                    "changeset_id": header.id, "risk": effective_risk, "reversible": reversible,
                    "preview": {"summary": header.summary, "lines": header._line_payload(),
                                "note": header.preview_note or ""},
                    "approve_url": header._approve_url()}

        header.write({"state": "applied"})
        header._post_provenance_notes()
        return {"status": "applied", "changeset_id": header.id, "summary": header.summary,
                "reversible": reversible, "result": outcome.get("result")}

    def _pyb_execute(self, header, callable_, arguments, meta, dry_run):
        env = self.env
        t0 = time.monotonic()

        if not dry_run and meta.get("has_side_effects"):
            raw = callable_(**(arguments or {}))
            outcome = raw if isinstance(raw, dict) else {"result": raw}
            outcome.setdefault("result", None)
            outcome["_duration_ms"] = int((time.monotonic() - t0) * 1000)
            return ({"result": outcome.get("result"),
                     "_duration_ms": outcome["_duration_ms"]}, [], True)

        mail_before = env["mail.mail"].sudo().search_count([])
        attach_before = env["ir.attachment"].sudo().search_count([])

        targets = self._pyb_static_targets(header.tool_name, meta, arguments)
        before_by = {model: self._pyb_snapshot(model, ids) for model, ids in targets}

        outcome = {}
        line_data = []
        side = False

        class _Rollback(Exception):
            pass

        try:
            with env.cr.savepoint():
                raw = callable_(**(arguments or {}))
                outcome = raw if isinstance(raw, dict) else {"result": raw}
                created = self._pyb_as_records(outcome.get("created"))
                written = self._pyb_as_records(outcome.get("written"))
                deleted = outcome.get("deleted") or []

                env.flush_all()
                post = {}
                for model, ids in targets:
                    post.setdefault(model, set()).update(ids)
                for rec in created:
                    post.setdefault(rec._name, set()).add(rec.id)
                for rec in written:
                    post.setdefault(rec._name, set()).add(rec.id)
                after_by = {m: self._pyb_snapshot(m, list(ids)) for m, ids in post.items()}

                line_data = self._pyb_build_lines(
                    before_by, after_by, deleted, dry_run=dry_run,
                    written_keys={(rec._name, rec.id) for rec in written})

                if (env["mail.mail"].sudo().search_count([]) != mail_before
                        or env["ir.attachment"].sudo().search_count([]) != attach_before):
                    side = True

                if dry_run:
                    raise _Rollback()
        except _Rollback:
            env.invalidate_all()
            outcome = {"result": None}

        outcome.setdefault("result", None)
        outcome["_duration_ms"] = int((time.monotonic() - t0) * 1000)
        return ({"result": outcome.get("result"), "_duration_ms": outcome["_duration_ms"]},
                line_data, side)

    def _pyb_snapshot_fields(self, Model):
        out = []
        for name, field in Model._fields.items():
            if name in _SNAP_SKIP or name.startswith(_SNAP_SKIP_PREFIX):
                continue
            if field.type == "binary":
                continue
            if not field.store and name != "display_name":
                continue
            out.append(name)
        return out

    def _pyb_snapshot(self, model, ids):
        ids = [i for i in (ids or []) if i]
        if not ids:
            return {}
        Model = self.env[model]
        names = self._pyb_snapshot_fields(Model)
        records = Model.browse(ids).exists()
        if not records:
            return {}
        try:
            rows = records.read(names)
        except (AccessError, UserError):
            rows = records.read([n for n in ("display_name", "name") if n in Model._fields]
                                or ["display_name"])
        return {row["id"]: {k: v for k, v in row.items() if k != "id"} for row in rows}

    def _pyb_build_lines(self, before_by, after_by, deleted, dry_run=False,
                         written_keys=frozenset()):
        lines = []
        seen_unlink = set()
        seq_models = (self._pyb_sequence_backed_models(set(before_by) | set(after_by))
                      if dry_run else frozenset())
        for model in sorted(set(before_by) | set(after_by)):
            before = before_by.get(model, {})
            after = after_by.get(model, {})
            for res_id in sorted(set(before) | set(after)):
                in_b, in_a = res_id in before, res_id in after
                if not in_b and in_a and (model, res_id) in written_keys:
                    _logger.warning(
                        "mcp.changeset: %s#%s was written with no pre-image - "
                        "the tool should declare it in _pyb_tool_targets",
                        model, res_id)
                    lines.append(self._mk_line(
                        model, res_id, "write", False, None, after[res_id],
                        display_after=self._pyb_name(model, res_id, after[res_id])))
                    continue
                if not in_b and in_a:
                    snap = after[res_id]
                    provisional = model in seq_models
                    name_after = self._pyb_name(model, res_id, snap)
                    if provisional:
                        name_after = "%s (provisional - final number assigned on commit)" % name_after
                    lines.append(self._mk_line(model, res_id, "create", False, None, snap,
                                               display_after=name_after))
                    for name in sorted(_SALIENT.intersection(snap)):
                        value = snap[name]
                        if value in (False, None, "", [], 0, 0.0):
                            continue
                        disp = None
                        if provisional and name in _PROVISIONAL_ON_CREATE:
                            disp = "%s (provisional)" % self._disp(value)
                        lines.append(self._mk_line(model, res_id, "create", name, None, value,
                                                   display_after=disp))
                elif in_b and not in_a:
                    snap = before[res_id]
                    seen_unlink.add((model, res_id))
                    lines.append(self._mk_line(model, res_id, "unlink", False, snap, None,
                                               display_before=self._pyb_name(model, res_id, snap)))
                else:
                    for change in diff_engine.diff_record(before[res_id], after[res_id]):
                        lines.append(self._mk_line(
                            model, res_id, "write", change["field"],
                            change["before"], change["after"]))
        for entry in deleted:
            if (entry["model"], entry["id"]) in seen_unlink:
                continue
            lines.append(self._mk_line(
                entry["model"], entry["id"], "unlink", False, entry.get("values"), None,
                display_before=entry.get("display")))
        return lines

    @staticmethod
    def _mk_line(model, res_id, op, field, before, after, display_before=None, display_after=None):
        return {"op": op, "res_model": model, "res_id": res_id, "field": field or False,
                "before": before, "after": after,
                "display_before": display_before, "display_after": display_after}

    @staticmethod
    def _pyb_name(model, res_id, snap):
        return (snap or {}).get("display_name") or (snap or {}).get("name") \
            or "%s#%s" % (model, res_id)

    def _pyb_sequence_backed_models(self, models_):
        codes = [m for m in (models_ or ()) if m in self.env]
        if not codes:
            return frozenset()
        return frozenset(self.env["ir.sequence"].sudo().with_context(
            active_test=False).search([("code", "in", codes)]).mapped("code"))

    def _pyb_static_targets(self, tool_name, meta, arguments):
        a = arguments or {}
        out = []
        model = a.get("model")
        if tool_name in ("update_records", "delete_records", "call_method") and model and a.get("ids"):
            out.append((model, list(a["ids"])))
        if tool_name in ("post_message", "activity_schedule") and model and a.get("id"):
            out.append((model, [a["id"]]))
        if tool_name in ("quote_confirm", "quote_send", "invoice_from_order") and a.get("order_id"):
            out.append(("sale.order", [a["order_id"]]))
            lines = self.env["sale.order.line"].sudo().search(
                [("order_id", "=", a["order_id"])]) if "sale.order.line" in self.env else None
            if lines:
                out.append(("sale.order.line", lines.ids))
        if tool_name == "invoice_post" and a.get("move_id"):
            out.append(("account.move", [a["move_id"]]))
        if tool_name == "payment_register" and a.get("move_ids"):
            out.append(("account.move", list(a["move_ids"])))
        if tool_name == "picking_validate" and a.get("picking_id"):
            out.append(("stock.picking", [a["picking_id"]]))
        if tool_name == "lead_qualify" and a.get("lead_id"):
            out.append(("crm.lead", [a["lead_id"]]))
        entry = self.env["mcp.tool.mixin"]._discover().get(tool_name)
        if entry and entry[0] in self.env:
            resolver = getattr(self.env[entry[0]], "_pyb_tool_targets", None)
            if resolver:
                try:
                    out += [(model, list(ids)) for model, ids in (resolver(tool_name, a) or [])]
                except Exception:
                    _logger.exception(
                        "mcp.changeset: _pyb_tool_targets failed for %s", tool_name)
        return [(model, ids) for model, ids in out if model in self.env and ids]

    @staticmethod
    def _pyb_as_records(value):
        if value is None:
            return []
        items = value if isinstance(value, (list, tuple)) else [value]
        out = []
        for item in items:
            if isinstance(item, models.BaseModel):
                out.extend(item)
        return out

    @staticmethod
    def _safe_json(value):
        import json
        try:
            json.dumps(value, default=str)
            return value
        except (TypeError, ValueError):
            return json.loads(json.dumps(value, default=str))

    def _write_lines(self, line_data):
        self.ensure_one()
        Line = self.env["mcp.changeset.line"].sudo()
        self.line_ids.unlink()
        vals = []
        for entry in line_data:
            before = entry.get("value_before", entry.get("before"))
            after = entry.get("value_after", entry.get("after"))
            vals.append({
                "changeset_id": self.id,
                "op": entry["op"],
                "res_model": entry["res_model"],
                "res_id": entry["res_id"],
                "field": entry.get("field") or False,
                "value_before": before,
                "value_after": after,
                "display_before": entry.get("display_before") or self._disp(before),
                "display_after": entry.get("display_after") or self._disp(after),
            })
        Line.create(vals)

    @staticmethod
    def _disp(value):
        if value in (None, False, "", [], {}):
            return ""
        if isinstance(value, (list, tuple)):
            if len(value) == 2 and isinstance(value[0], int) and isinstance(value[1], str):
                return value[1]
            return "%s item(s)" % len(value)
        text = str(value)
        return text if len(text) <= 140 else text[:137] + "..."

    def _line_payload(self):
        self.ensure_one()
        return [{
            "op": line.op, "model": line.res_model, "id": line.res_id,
            "field": line.field or None,
            "before": line.display_before or "", "after": line.display_after or "",
        } for line in self.line_ids]

    def _approve_url(self):
        self.ensure_one()
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "")
        return "%s/odoo/action-mcp_server_pyb.action_mcp_changeset/%s" % (base.rstrip("/"), self.id)

    def action_approve(self):
        self.ensure_one()
        if self.state != "previewed":
            raise UserError(self.env._("Only a previewed change-set can be approved."))
        if not (self.env.user.has_group("mcp_server_pyb.group_mcp_manager")
                or self.env.user == self.user_id):
            raise AccessError(self.env._(
                "Only an MCP Manager or the user the change ran as may approve it."))
        entry = self.env["mcp.tool.mixin"].sudo()._discover().get(self.tool_name)
        if not entry:
            raise UserError(self.env._("Tool %s is no longer registered.", self.tool_name))
        model_name, method_name, meta = entry
        arguments = (self.payload or {}).get("arguments") or {}
        run_env = self.env(user=self.user_id.id)
        callable_ = getattr(run_env[model_name], method_name)
        outcome, line_data, _side = self.sudo()._pyb_execute(
            self, callable_, arguments, meta, dry_run=False)
        self._write_lines(line_data)
        self.write({
            "state": "applied",
            "decision": "allow",
            "decision_reason": "approved by %s" % self.env.user.display_name,
            "summary": diff_engine.summarise(line_data) if line_data else self.summary,
            "duration_ms": outcome.get("_duration_ms", 0),
            "preview_note": False,
        })
        self._post_provenance_notes()
        if meta.get("has_side_effects"):
            return {"type": "ir.actions.client", "tag": "reload"}
        return self._open_form_action(self.id)

    def action_reject(self):
        self.ensure_one()
        if self.state != "previewed":
            raise UserError(self.env._("Only a previewed change-set can be rejected."))
        self.write({"state": "failed",
                    "decision": "refused",
                    "decision_reason": "rejected by %s" % self.env.user.display_name,
                    "summary": (self.summary or self.tool_name) + " - rejected"})
        return True

    def action_undo(self):
        self.ensure_one()
        if self.state != "applied":
            raise UserError(self.env._("Only an applied change-set can be undone."))
        self._check_undo_access()

        lines = self.line_ids
        creates = lines.filtered(lambda l: l.op == "create" and not l.field)
        writes = lines.filtered(lambda l: l.op == "write" and l.field)
        unlinks = lines.filtered(lambda l: l.op == "unlink" and not l.field)

        revert = self.sudo().create({
            "tool_name": "undo:%s" % (self.tool_name or ""),
            "surface": self.surface,
            "user_id": self.env.uid,
            "risk": self.risk,
            "reversible": "yes",
            "decision": "allow",
            "decision_reason": "undo of change-set #%s by %s" % (self.id, self.env.user.display_name),
            "revert_of_id": self.id,
            "state": "draft",
            "payload": {"undo_of": self.id},
        })

        revert_lines = []
        id_map = {}

        for model in dict.fromkeys(unlinks.mapped("res_model")):
            for line in unlinks.filtered(lambda l: l.res_model == model).sorted(lambda l: l.res_id):
                vals = self._recreate_vals(model, line.value_before or {}, id_map)
                rec = self.env[model].create(vals)
                id_map[(model, line.res_id)] = rec.id
                revert_lines.append(self._mk_line(
                    model, rec.id, "create", False, None, line.value_before,
                    display_after=rec.display_name))

        for line in writes:
            rec = self.env[line.res_model].browse(line.res_id).exists()
            if not rec:
                continue
            rec.write({line.field: self._coerce(line.res_model, line.field, line.value_before)})
            revert_lines.append(self._mk_line(
                line.res_model, line.res_id, "write", line.field,
                line.value_after, line.value_before,
                display_before=line.display_after, display_after=line.display_before))

        for line in creates.sorted(lambda l: (l.res_model, l.res_id), reverse=True):
            revert_lines.append(self._mk_line(
                line.res_model, line.res_id, "unlink", False, line.value_after, None,
                display_before=line.display_after))
            rec = self.env[line.res_model].browse(line.res_id).exists()
            if rec:
                rec.unlink()

        revert._write_lines(revert_lines)
        revert.write({
            "state": "applied",
            "summary": "Undo of #%s - %s" % (
                self.id, diff_engine.summarise([
                    {"op": rl["op"], "res_model": rl["res_model"],
                     "res_id": rl["res_id"], "field": rl.get("field")}
                    for rl in revert_lines]) or "no change"),
        })
        self.write({"state": "reverted", "reverted_by_id": revert.id})
        self.line_ids.write({"reverted": True})
        revert._post_provenance_notes()
        return self._open_form_action(revert.id)

    def _check_undo_access(self):
        self.ensure_one()
        need = {
            "write": self.line_ids.filtered(lambda l: l.op == "write"),
            "unlink": self.line_ids.filtered(lambda l: l.op == "create" and not l.field),
            "create": self.line_ids.filtered(lambda l: l.op == "unlink" and not l.field),
        }
        for operation, group in need.items():
            for model in dict.fromkeys(group.mapped("res_model")):
                ids = [l.res_id for l in group if l.res_model == model]
                records = self.env[model].browse(ids).exists()
                try:
                    (records or self.env[model]).check_access(operation)
                except AccessError as error:
                    raise AccessError(self.env._(
                        "You cannot undo this change-set: it needs '%(op)s' rights on "
                        "%(model)s that you do not have.\n%(detail)s",
                        op=operation, model=model, detail=error)) from error

    def _recreate_vals(self, model, snapshot, id_map):
        Model = self.env[model]
        skip = {"id", "display_name", "create_date", "create_uid", "write_date", "write_uid"}
        vals = {}
        for name, value in (snapshot or {}).items():
            if name in skip:
                continue
            field = Model._fields.get(name)
            if not field or not field.store:
                continue
            writable = (not field.compute) or bool(getattr(field, "inverse", False))
            if not writable or field.readonly and not getattr(field, "inverse", False):
                continue
            if field.type == "many2one":
                rid = value[0] if isinstance(value, (list, tuple)) else value
                if rid:
                    vals[name] = id_map.get((field.comodel_name, rid), rid)
            elif field.type == "many2many":
                ids = [id_map.get((field.comodel_name, i), i) for i in (value or [])]
                vals[name] = [Command.set(ids)]
            elif field.type == "one2many":
                continue
            elif field.type == "binary":
                continue
            elif value not in (None, False) or field.type in ("boolean",):
                vals[name] = value
        return vals

    def _coerce(self, model, field_name, value):
        field = self.env[model]._fields.get(field_name)
        if not field:
            return value
        if field.type == "many2one":
            return value[0] if isinstance(value, (list, tuple)) else value
        if field.type in ("many2many", "one2many"):
            return [Command.set(list(value or []))]
        return value

    def _post_provenance_notes(self):
        self.ensure_one()
        badge = Markup('<span class="badge text-bg-info o_mcp_badge">MCP</span> ')
        if self.revert_of_id:
            body = badge + Markup("Reverted by %s — change-set #%s (undo of #%s)") % (
                self.env.user.display_name, self.id, self.revert_of_id.id)
        else:
            label = "agent" if self.agent_ref else ("key" if self.key_id else "user")
            who = self.agent_ref or self.key_name \
                or (self.user_id.display_name if self.user_id else "AI")
            body = badge + Markup("Modified by AI (%s %s) — change-set #%s") % (
                label, who, self.id)
        seen = set()
        for line in self.line_ids:
            pair = (line.res_model, line.res_id)
            if pair in seen or (line.op == "unlink" and not line.field):
                continue
            seen.add(pair)
            if line.res_model not in self.env:
                continue
            record = self.env[line.res_model].browse(line.res_id).exists()
            if record and hasattr(record, "message_post"):
                try:
                    record.sudo().message_post(body=body, subtype_xmlid="mail.mt_note")
                except Exception:
                    _logger.exception("MCP provenance note failed on %s", pair)

    @staticmethod
    def _open_form_action(res_id):
        return {
            "type": "ir.actions.act_window",
            "res_model": "mcp.changeset",
            "res_id": res_id,
            "view_mode": "form",
            "target": "current",
        }
