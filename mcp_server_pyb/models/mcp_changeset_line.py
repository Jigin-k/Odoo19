from odoo import fields, models

OPS = [
    ("create", "Create"),
    ("write", "Write"),
    ("unlink", "Delete"),
]


class McpChangesetLine(models.Model):
    _name = "mcp.changeset.line"
    _description = "MCP Change-set Line"
    _order = "changeset_id, res_model, res_id, field"

    changeset_id = fields.Many2one(
        "mcp.changeset", required=True, ondelete="cascade", index=True)
    op = fields.Selection(OPS, required=True)
    res_model = fields.Char(required=True, index=True)
    res_id = fields.Integer(required=True, index=True)
    field = fields.Char(help="Empty for a whole-record create/unlink summary line.")

    value_before = fields.Json()
    value_after = fields.Json()
    display_before = fields.Char()
    display_after = fields.Char()

    reverted = fields.Boolean(default=False, help="Set when this line's inverse has been applied.")

    def name_get(self):
        result = []
        for line in self:
            label = f"{line.res_model}#{line.res_id}"
            if line.field:
                label = f"{label}.{line.field}"
            result.append((line.id, f"[{line.op}] {label}"))
        return result
