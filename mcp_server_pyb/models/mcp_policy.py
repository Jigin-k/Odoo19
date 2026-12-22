from odoo import api, fields, models

from ..engine import provenance

REDACTED = "***"

RISK_LEVELS = [
    ("low", "Low"),
    ("medium", "Medium"),
    ("high", "High"),
    ("critical", "Critical"),
]

_CRUD_FLAG = {
    "create": "can_create", "write": "can_write", "unlink": "can_unlink",
    "call": "can_call_method", "side_effect": "can_write", "read": "can_read",
}


class McpPolicy(models.Model):
    _name = "mcp.policy"
    _description = "MCP Access Policy"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company,
        help="Leave empty to share this policy across every company. Set one "
             "to keep it - and the keys/agents pinned to it - private to that "
             "company's users.")
    note = fields.Text(help="Free-text description of what this policy is for.")

    group_ids = fields.Many2many(
        "res.groups", string="Applies to Groups",
        help="When the Copilot cannot find an agent policy it uses the policy "
             "whose groups the user is in. Leave empty for a key-only policy.")

    model_allowlist = fields.Text(
        help="Newline- or comma-separated model names this policy may touch at "
             "all. Empty means 'every model the underlying ACL already allows'.")

    can_read = fields.Boolean(default=True)
    can_create = fields.Boolean(default=False)
    can_write = fields.Boolean(default=False)
    can_unlink = fields.Boolean(default=False)
    can_call_method = fields.Boolean(
        default=False, string="Allow call_method",
        help="Whitelisted public methods only; '_'-prefixed methods are always blocked.")

    surface_mcp = fields.Boolean("Allow on external MCP clients", default=True)
    surface_copilot = fields.Boolean("Allow in the in-Odoo Copilot", default=True)
    surface_agent = fields.Boolean("Allow for scheduled agents", default=False)

    risk_ceiling = fields.Selection(
        RISK_LEVELS, default="medium", required=True,
        help="Calls whose per-call effective risk exceeds this return "
             "'approval_required' with a preview (plan 5.6). The enforced value "
             "is resolved per call from tool/model/field risk, not the "
             "decorator's floor.")
    allow_irreversible = fields.Boolean(
        default=False,
        help="Off by default. Posting a journal entry, validating a picking or "
             "sending mail is refused unless this is set - and it is ignored "
             "entirely once a thread has read untrusted content (plan 5.7).")

    rate_limit_per_minute = fields.Integer(
        default=120, help="Token-bucket refill rate for keys bound to this policy.")
    rate_limit_burst = fields.Integer(
        default=0, help="Bucket capacity; 0 = one minute's worth.")
    egress_id = fields.Many2one(
        "mcp.egress", string="Egress Budget", check_company=True,
        help="Per-day row/byte read budget shared across all read tools (plan 5.11).")
    search_row_cap = fields.Integer(
        default=200,
        help="Max rows search_records returns unless raised here. read_group is "
             "never capped - it returns aggregates, not rows.")
    allow_export = fields.Boolean(
        "Allow export_records", default=False,
        help="export_records is risk='high' and off until explicitly granted "
             "(plan 5.11 - the exfiltration path).")

    key_ids = fields.One2many("mcp.key", "policy_id", string="Keys")
    key_count = fields.Integer(compute="_compute_key_count")

    @api.depends("key_ids")
    def _compute_key_count(self):
        for policy in self:
            policy.key_count = len(policy.key_ids)

    @api.model
    def _resolve(self, *, key=None, agent=None, user=None):
        if key and key.policy_id:
            return key.policy_id
        if agent and getattr(agent, "policy_id", False):
            return agent.policy_id
        if user:
            domain = [("group_ids.all_user_ids", "in", user.id)]
            found = self.sudo().search(domain + [("company_id", "=", user.company_id.id)], limit=1)
            if found:
                return found
            found = self.sudo().search(domain + [("company_id", "=", False)], limit=1)
            if found:
                return found
        return self.env.ref("mcp_server_pyb.policy_default_readonly", raise_if_not_found=False) \
            or self.browse()

    @staticmethod
    def _csv(text):
        if not text:
            return set()
        return {token.strip() for chunk in text.split("\n")
                for token in chunk.split(",") if token.strip()}

    def _field_map(self, text):
        out = {}
        for entry in self._csv(text):
            if "." in entry:
                model, field = entry.rsplit(".", 1)
            else:
                model, field = "*", entry
            out.setdefault(model, set()).add(field)
        return out

    def _field_allowed_explicitly(self, model, field):
        return False

    def _is_denied_field(self, model, field):
        self.ensure_one()
        if field in ("id",):
            return False
        if self._field_allowed_explicitly(model, field):
            return False
        return bool(provenance.is_pii_field(field))

    def _denied_fields(self, model, fields_touched):
        return {f for f in (fields_touched or []) if self._is_denied_field(model, f)}

    def _scrub_result(self, result, model=None):
        self.ensure_one()
        if not isinstance(result, dict):
            return result
        row_model = result.get("model") or model
        verdict = {}

        def denied(field):
            if field not in verdict:
                if field == "id" or self._field_allowed_explicitly(row_model, field):
                    verdict[field] = False
                else:
                    verdict[field] = (self._is_denied_field(row_model, field)
                                      or provenance.looks_like_secret_field(field))
            return verdict[field]

        for bucket in ("records", "messages", "groups", "rows"):
            rows = result.get(bucket)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for field in list(row):
                    if denied(field):
                        row[field] = REDACTED
        return result

    def _apply_domain_filter(self, tool_meta, arguments):
        return arguments

    def _tool_list_refusal(self, name):
        return None

    @staticmethod
    def _infer_crud(tool_meta):
        if tool_meta.get("crud"):
            return tool_meta["crud"]
        if tool_meta.get("has_side_effects"):
            return "side_effect"
        if tool_meta.get("writes"):
            return "write"
        return "read"

    def check_call(self, tool_meta, model=None, fields_touched=None, tainted=False, surface=None):
        self.ensure_one()
        if isinstance(tool_meta, str):
            tool_meta = self.env["mcp.tool.mixin"]._tool_meta(tool_meta) or {"name": tool_meta}
        name = tool_meta.get("name")
        crud = self._infer_crud(tool_meta)

        surface_flag = {"mcp": self.surface_mcp, "copilot": self.surface_copilot,
                        "agent": self.surface_agent}
        if surface and not surface_flag.get(surface, False):
            return "refused", "policy '%s' does not allow the '%s' surface" % (self.name, surface), "low"

        listed = self._tool_list_refusal(name)
        if listed:
            return "refused", listed, "low"

        if model:
            models_allow = self._csv(self.model_allowlist)
            if models_allow and model not in models_allow:
                return "refused", "model '%s' is not on the policy model allowlist" % model, "low"

        if name == "export_records":
            if not self.allow_export:
                return ("refused",
                        "export_records is off until policy '%s' enables 'Allow export_records'"
                        % self.name, "high")
            denied = self._denied_fields(model, fields_touched)
            if denied:
                return ("refused",
                        "export_records cannot include policy-denied field(s): %s"
                        % ", ".join(sorted(denied)), "high")
            return "allow", "", "high"

        flag = _CRUD_FLAG.get(crud)
        if flag and not self[flag]:
            return "refused", "policy '%s' does not grant '%s'" % (self.name, crud), "low"

        if crud in ("create", "write"):
            denied = self._denied_fields(model, fields_touched)
            if denied:
                return ("refused",
                        "policy '%s' denies writing field(s): %s"
                        % (self.name, ", ".join(sorted(denied))), "high")

        tool_risk = tool_meta.get("risk", "low")
        model_risk = provenance.default_model_risk(model) if model else provenance.RISK_LOW
        field_risk = provenance.RISK_LOW
        for field_name in (fields_touched or []):
            if provenance.is_pii_field(field_name):
                field_risk = provenance.RISK_HIGH
        effective = provenance.effective_risk(tool_risk, model_risk, field_risk, tainted=tainted)

        if crud == "read":
            return "allow", "", effective

        ceiling = provenance.RISK_LOW if tainted else self.risk_ceiling
        if provenance.RISK_ORDER.get(effective, 0) > provenance.RISK_ORDER.get(ceiling, 1):
            return ("approval_required",
                    "effective risk '%s' exceeds the %sceiling '%s'" % (
                        effective, "tainted " if tainted else "", ceiling),
                    effective)
        return "allow", "", effective
