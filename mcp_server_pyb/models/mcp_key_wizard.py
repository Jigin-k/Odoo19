from odoo import fields, models

from .mcp_key import SCOPES


class McpKeyNew(models.TransientModel):
    _name = "mcp.key.new"
    _description = "Create an MCP Bearer Key"

    name = fields.Char(
        required=True, help="Human label, e.g. 'Claude Desktop - Finance'.")
    user_id = fields.Many2one(
        "res.users", string="Acts As", required=True,
        default=lambda self: self.env.user,
        help="Every ORM call this key makes runs as this user, subject to that "
             "user's ACLs and record rules. The key can only ever narrow.")
    scope = fields.Selection(SCOPES, default="read", required=True)
    policy_id = fields.Many2one(
        "mcp.policy", string="Policy",
        help="Resolved before any tool runs. Without one, a conservative "
             "read-only default applies.")
    expiry = fields.Datetime(
        help="After this the key is rejected. Empty = no expiry.")
    ip_allow = fields.Char(
        "IP Allowlist",
        help="Addresses and CIDR ranges this key may connect from, separated by "
             "commas or spaces - e.g. '203.0.113.4 10.0.0.0/8'. Empty means any "
             "address.")

    def action_create_key(self):
        self.ensure_one()
        key = self.env["mcp.key"].create({
            "name": self.name,
            "user_id": self.user_id.id,
            "scope": self.scope,
            "policy_id": self.policy_id.id or False,
            "expiry": self.expiry or False,
            "ip_allow": self.ip_allow or False,
        })
        return key._show_secret_action()


class McpKeyShow(models.AbstractModel):
    _name = "mcp.key.show"
    _description = "MCP Bearer Key - shown once"

    id = fields.Id()
    name = fields.Char(readonly=True)
    secret = fields.Char(readonly=True)
