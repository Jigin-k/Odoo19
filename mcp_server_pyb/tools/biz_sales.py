from odoo import Command, models
from odoo.exceptions import UserError

from ..engine.schema import DOMAIN_HELP
from ..models.mcp_tool_mixin import mcp_tool


class McpToolBizSales(models.AbstractModel):
    _name = "mcp.tool.biz.sales"
    _description = "MCP Tools: Sales workflows"
    _inherit = "mcp.tool.mixin"

    def _require(self, module):
        if not self.env["ir.module.module"]._pyb_installed(module):
            raise UserError(self.env._(
                "This tool needs the '%s' module, which is not installed.", module))

    @mcp_tool(
        "quote_create", title="Create a quotation", scopes=("read_write",),
        risk="medium", writes=True, crud="create",
        description="Create a draft sale order for a customer with the given lines. "
                    "Line price, tax, UoM and description are left to Odoo's own "
                    "computes so they are always correct.",
        params=[
            {"name": "partner_id", "type": "integer", "required": True},
            {"name": "lines", "type": "array", "items": {"type": "object"}, "required": True,
             "description": "[{product_id, product_uom_qty, price_unit?}]."},
            {"name": "pricelist_id", "type": "integer"},
            {"name": "validity_date", "type": "string", "format": "date"},
        ])
    def quote_create(self, partner_id, lines, pricelist_id=None, validity_date=None):
        self._require("sale_management")
        Order = self.env["sale.order"]
        Order.check_access("create")
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(self.env._("No customer with id %s.", partner_id))
        if not lines:
            raise UserError(self.env._("A quotation needs at least one line."))
        vals = {"partner_id": partner_id}
        if pricelist_id:
            vals["pricelist_id"] = pricelist_id
        if validity_date:
            vals["validity_date"] = validity_date
        order = Order.create(vals)
        commands = []
        for line in lines:
            if not line.get("product_id"):
                raise UserError(self.env._("Every line needs a 'product_id'."))
            line_vals = {"product_id": line["product_id"],
                         "product_uom_qty": line.get("product_uom_qty", 1.0)}
            if line.get("price_unit") is not None:
                line_vals["price_unit"] = line["price_unit"]
            commands.append(Command.create(line_vals))
        order.write({"order_line": commands})
        return {
            "created": [order, order.order_line],
            "result": {"order_id": order.id, "name": order.display_name,
                       "state": order.state, "amount_total": order.amount_total,
                       "line_ids": order.order_line.ids},
        }

    @mcp_tool(
        "quote_confirm", title="Confirm a quotation", scopes=("read_write",),
        risk="high", writes=True, crud="write",
        description="Confirm a draft/sent quotation into a sale order. Partially "
                    "reversible - only until a delivery or invoice exists (plan 5.6), "
                    "so it needs approval unless the policy allows irreversible ops.",
        params=[{"name": "order_id", "type": "integer", "required": True}])
    def quote_confirm(self, order_id):
        self._require("sale_management")
        order = self.env["sale.order"].browse(order_id).exists()
        if not order:
            raise UserError(self.env._("No sale order with id %s.", order_id))
        order.check_access("write")
        if order.state not in ("draft", "sent"):
            raise UserError(self.env._("Order %(name)s is already %(state)s.",
                                       name=order.display_name, state=order.state))
        order.action_confirm()
        return {"written": [order, order.order_line],
                "result": {"order_id": order.id, "state": order.state,
                           "picking_ids": order.picking_ids.ids if "picking_ids" in order._fields else []}}

    @mcp_tool(
        "quote_send", title="Email a quotation", scopes=("read_write",),
        risk="medium", has_side_effects=True, crud="side_effect",
        description="Mark the quotation as sent and log it on the chatter. Cannot "
                    "be previewed. NOTE: a mail template is not wired in the free "
                    "module - it sets state to 'sent' and posts a note; attach a "
                    "template for real delivery.",
        params=[
            {"name": "order_id", "type": "integer", "required": True},
            {"name": "note", "type": "string"},
        ])
    def quote_send(self, order_id, note=None):
        self._require("sale_management")
        order = self.env["sale.order"].browse(order_id).exists()
        if not order:
            raise UserError(self.env._("No sale order with id %s.", order_id))
        order.check_access("write")
        order.message_post(body=note or self.env._("Quotation sent to the customer (via MCP)."),
                           subtype_xmlid="mail.mt_note")
        if order.state == "draft":
            order.write({"state": "sent"})
        return {"written": order,
                "result": {"order_id": order.id, "state": order.state, "emailed": False}}

    @mcp_tool(
        "sale_margin_report", title="Sale margin report", risk="low",
        description="Revenue and (when sale_margin is installed) margin for sale "
                    "order lines matching a domain, grouped as requested. "
                    "Read-only - compiled to read_group.",
        params=[
            {"name": "domain", "type": "array", "default": [],
             "description": DOMAIN_HELP},
            {"name": "groupby", "type": "array", "items": {"type": "string"},
             "default": ["order_id.user_id"]},
        ])
    def sale_margin_report(self, domain=None, groupby=None):
        self._require("sale_management")
        Line = self.env["sale.order.line"]
        groupby = groupby or ["order_id.user_id"]
        aggregates = ["price_subtotal:sum", "__count"]
        if "margin" in Line._fields:
            aggregates.insert(1, "margin:sum")
        rows = Line._read_group(domain or [], groupby=groupby, aggregates=aggregates)
        keys = list(groupby) + aggregates
        return {"model": "sale.order.line",
                "groups": [dict(zip(keys, row)) for row in rows]}
