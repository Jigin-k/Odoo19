import re

from odoo import api, fields, models

from ..engine.jsonrpc import INVALID_PARAMS, JsonRpcError

_PLACEHOLDER = re.compile(r"{([A-Za-z_][A-Za-z0-9_]*)}")


class McpPrompt(models.Model):
    _name = "mcp.prompt"
    _description = "MCP Prompt (Slash Command)"
    _order = "name"

    name = fields.Char(required=True, index=True, help="Slash-command name, e.g. 'overdue-invoices'.")
    title = fields.Char()
    description = fields.Text()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company,
        help="Leave empty to offer this prompt to every company.")

    template = fields.Text(
        required=True,
        help="The prompt body. Use {argument_name} placeholders; they are "
             "filled from the arguments below at prompts/get time.")
    argument_ids = fields.One2many("mcp.prompt.argument", "prompt_id", string="Arguments")

    surface_mcp = fields.Boolean("External MCP clients", default=True)
    surface_copilot = fields.Boolean("In-Odoo Copilot", default=True)

    _name_uniq = models.Constraint(
        "UNIQUE (name)", "A prompt with this name already exists.")

    @api.model
    def _list(self, surface="mcp"):
        domain = [("surface_mcp", "=", True)] if surface == "mcp" else [("surface_copilot", "=", True)]
        return [{
            "name": p.name,
            "title": p.title or p.name,
            "description": p.description or "",
            "arguments": [{
                "name": a.name, "description": a.description or "", "required": a.required,
            } for a in p.argument_ids],
        } for p in self.search(domain)]

    def _render(self, arguments):
        self.ensure_one()
        arguments = arguments or {}
        declared = {a.name for a in self.argument_ids}
        missing = [a.name for a in self.argument_ids
                   if a.required and not str(arguments.get(a.name, "")).strip()]
        if missing:
            raise JsonRpcError(
                INVALID_PARAMS,
                "Missing required argument(s): %s" % ", ".join(sorted(missing)))

        def _swap(match):
            key = match.group(1)
            if key in arguments:
                return str(arguments[key])
            return "" if key in declared else match.group(0)

        text = _PLACEHOLDER.sub(_swap, self.template or "")
        return {
            "description": self.description or self.title or self.name,
            "messages": [{
                "role": "user",
                "content": {"type": "text", "text": text},
            }],
        }

    def render_prompt(self, arguments):
        return self._render(arguments)


class McpPromptArgument(models.Model):
    _name = "mcp.prompt.argument"
    _description = "MCP Prompt Argument"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    prompt_id = fields.Many2one("mcp.prompt", required=True, ondelete="cascade")
    name = fields.Char(required=True)
    description = fields.Char()
    required = fields.Boolean(default=False)
