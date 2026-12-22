from odoo import api, fields, models

from ..engine import provenance

TRUST_LEVELS = [
    (provenance.TRUSTED, "Trusted"),
    (provenance.INTERNAL, "Internal"),
    (provenance.UNTRUSTED, "Untrusted"),
]

_RULE_VERSION = {"n": 0}

_RULE_MAP_CACHE = {"version": None, "map": {}}


class McpTrustRule(models.Model):
    _name = "mcp.trust.rule"
    _description = "MCP Content Trust Rule"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    name = fields.Char(compute="_compute_name", store=True)

    model_name = fields.Char(
        "Model", index=True,
        help="Technical model name, e.g. 'crm.lead'. Leave empty to match a "
             "field name on every model.")
    field_name = fields.Char(
        "Field", index=True,
        help="Field name, e.g. 'description'. Leave empty to classify every "
             "field of the model.")

    trust_level = fields.Selection(
        TRUST_LEVELS, required=True, default=provenance.INTERNAL,
        help="Where a value from this model/field lands when it enters an AI "
             "context. 'untrusted' content taints the thread (plan 5.7).")
    note = fields.Char()
    is_default = fields.Boolean(
        help="Shipped as default data. Edit freely; your change survives module "
             "upgrades because these rows are noupdate.")

    @api.depends("model_name", "field_name", "trust_level")
    def _compute_name(self):
        labels = dict(TRUST_LEVELS)
        for rule in self:
            target = rule.model_name or "*"
            if rule.field_name:
                target = f"{target}.{rule.field_name}"
            rule.name = f"{target} -> {labels.get(rule.trust_level, rule.trust_level)}"

    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        _RULE_VERSION["n"] += 1
        return rules

    def write(self, vals):
        res = super().write(vals)
        _RULE_VERSION["n"] += 1
        return res

    def unlink(self):
        _RULE_VERSION["n"] += 1
        return super().unlink()

    @api.model
    def _rule_map(self):
        version = _RULE_VERSION["n"]
        if _RULE_MAP_CACHE["version"] != version:
            rules = {}
            for rule in self.sudo().with_context(active_test=True).search([]):
                rules[(rule.model_name or None, rule.field_name or None)] = rule.trust_level
            _RULE_MAP_CACHE["version"] = version
            _RULE_MAP_CACHE["map"] = rules
        return dict(_RULE_MAP_CACHE["map"])
