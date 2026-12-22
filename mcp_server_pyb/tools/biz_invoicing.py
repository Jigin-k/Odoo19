from odoo import models
from odoo.exceptions import UserError

from ..models.mcp_tool_mixin import mcp_tool


class McpToolBizInvoicing(models.AbstractModel):
    _name = "mcp.tool.biz.invoicing"
    _description = "MCP Tools: Invoicing workflows"
    _inherit = "mcp.tool.mixin"

    def _require_account(self):
        if not self.env["ir.module.module"]._pyb_installed("account"):
            raise UserError(self.env._("This tool needs the Accounting/Invoicing module."))

    @mcp_tool(
        "invoice_from_order", title="Create invoice from a sale order",
        scopes=("read_write",), risk="medium", writes=True, crud="create",
        description="Create a draft customer invoice from a confirmed sale order "
                    "(respecting the invoicing policy and what is left to invoice). "
                    "The draft is reversible - Undo unlinks it.",
        params=[{"name": "order_id", "type": "integer", "required": True}])
    def invoice_from_order(self, order_id):
        self._require_account()
        order = self.env["sale.order"].browse(order_id).exists()
        if not order:
            raise UserError(self.env._("No sale order with id %s.", order_id))
        order.check_access("write")
        if order.state != "sale":
            raise UserError(self.env._("Order %s must be confirmed first.", order.display_name))
        if order.invoice_status not in ("to invoice", "upselling"):
            raise UserError(self.env._("Order %(name)s has nothing to invoice (status: %(st)s).",
                                       name=order.display_name, st=order.invoice_status))
        invoices = order._create_invoices()
        return {"created": invoices, "written": order,
                "result": {"order_id": order.id, "invoice_ids": invoices.ids,
                           "invoice_names": invoices.mapped("display_name")}}

    @mcp_tool(
        "invoice_post", title="Post an invoice", scopes=("read_write",),
        risk="critical", writes=True, crud="write",
        description="Post (validate) a draft invoice. IRREVERSIBLE - the "
                    "change-set engine refuses this under the default policy and "
                    "the reason suggests a credit note (plan 5.6).",
        params=[{"name": "move_id", "type": "integer", "required": True}])
    def invoice_post(self, move_id):
        self._require_account()
        move = self.env["account.move"].browse(move_id).exists()
        if not move:
            raise UserError(self.env._("No journal entry with id %s.", move_id))
        move.check_access("write")
        if move.state == "posted":
            raise UserError(self.env._("Move %s is already posted.", move.display_name))
        move.action_post()
        return {"written": move,
                "result": {"move_id": move.id, "state": move.state, "name": move.name}}

    @mcp_tool(
        "payment_register", title="Register a payment", scopes=("read_write",),
        risk="high", writes=True, crud="write",
        description="Register a payment against one or more posted invoices. "
                    "Irreversible - reconciliation and (optionally) a posted "
                    "payment entry follow.",
        params=[
            {"name": "move_ids", "type": "array", "items": {"type": "integer"}, "required": True},
            {"name": "journal_id", "type": "integer"},
            {"name": "amount", "type": "number"},
            {"name": "payment_date", "type": "string", "format": "date"},
        ])
    def payment_register(self, move_ids, journal_id=None, amount=None, payment_date=None):
        self._require_account()
        moves = self.env["account.move"].browse(move_ids or []).exists()
        if not moves:
            raise UserError(self.env._("No journal entries found for %s.", move_ids))
        moves.check_access("write")
        wizard_vals = {}
        if journal_id:
            wizard_vals["journal_id"] = journal_id
        if amount is not None:
            wizard_vals["amount"] = amount
        if payment_date:
            wizard_vals["payment_date"] = payment_date
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=moves.ids).create(wizard_vals)
        returned = wizard.action_create_payments()
        return {"written": moves,
                "result": {"move_ids": moves.ids, "return": self._pyb_jsonify(returned)}}

    @mcp_tool(
        "reconcile_suggest", title="Suggest reconciliations", risk="low",
        description="Propose bank-statement-line <-> open-item matches by amount. "
                    "Read-only: returns suggestions, never reconciles.",
        params=[{"name": "statement_line_ids", "type": "array",
                 "items": {"type": "integer"}, "required": True}])
    def reconcile_suggest(self, statement_line_ids):
        self._require_account()
        lines = self.env["account.bank.statement.line"].browse(
            statement_line_ids or []).exists()
        AML = self.env["account.move.line"]
        out = []
        for line in lines:
            candidates = AML.search([
                ("parent_state", "=", "posted"),
                ("reconciled", "=", False),
                ("account_id.reconcile", "=", True),
                ("amount_residual", "in", [line.amount, -line.amount]),
            ], limit=5)
            out.append({
                "statement_line_id": line.id,
                "label": line.payment_ref,
                "amount": line.amount,
                "suggestions": [{"move_line_id": ml.id, "move": ml.move_id.display_name,
                                 "partner": ml.partner_id.display_name,
                                 "amount_residual": ml.amount_residual} for ml in candidates],
            })
        return {"statement_lines": out}
