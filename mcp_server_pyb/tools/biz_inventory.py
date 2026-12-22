from odoo import models
from odoo.exceptions import UserError

from ..models.mcp_tool_mixin import mcp_tool


class McpToolBizInventory(models.AbstractModel):
    _name = "mcp.tool.biz.inventory"
    _description = "MCP Tools: Inventory workflows"
    _inherit = "mcp.tool.mixin"

    def _require_stock(self):
        if not self.env["ir.module.module"]._pyb_installed("stock"):
            raise UserError(self.env._("This tool needs the Inventory module."))

    @mcp_tool(
        "stock_availability", title="Stock availability", risk="low",
        description="On-hand, forecasted and free-to-use quantities for products, "
                    "optionally at one location. Read-only.",
        params=[
            {"name": "product_ids", "type": "array", "items": {"type": "integer"}, "required": True},
            {"name": "location_id", "type": "integer"},
        ])
    def stock_availability(self, product_ids, location_id=None):
        self._require_stock()
        products = self.env["product.product"].browse(product_ids or []).exists()
        if location_id:
            products = products.with_context(location=location_id)
        out = []
        for product in products:
            out.append({
                "product_id": product.id,
                "name": product.display_name,
                "qty_available": product.qty_available,
                "virtual_available": product.virtual_available,
                "free_qty": getattr(product, "free_qty", product.qty_available),
            })
        return {"location_id": location_id, "products": out}

    @mcp_tool(
        "picking_validate", title="Validate a picking", scopes=("read_write",),
        risk="critical", writes=True, crud="write",
        description="Validate (transfer) a picking. IRREVERSIBLE - quants move. "
                    "Refused under the default policy (plan 5.6).",
        params=[
            {"name": "picking_id", "type": "integer", "required": True},
            {"name": "force", "type": "boolean", "default": False},
        ])
    def picking_validate(self, picking_id, force=False):
        self._require_stock()
        picking = self.env["stock.picking"].browse(picking_id).exists()
        if not picking:
            raise UserError(self.env._("No picking with id %s.", picking_id))
        picking.check_access("write")
        if force and hasattr(picking, "action_set_quantities_to_reservation"):
            picking.action_set_quantities_to_reservation()
        returned = picking.button_validate()
        return {"written": picking,
                "result": {"picking_id": picking.id, "state": picking.state,
                           "return": self._pyb_jsonify(returned)}}

    @mcp_tool(
        "replenish_suggest", title="Suggest replenishment", risk="low",
        description="Reordering rules currently below their minimum, with the "
                    "suggested quantity to order. Read-only.",
        params=[{"name": "warehouse_id", "type": "integer"}])
    def replenish_suggest(self, warehouse_id=None):
        self._require_stock()
        rules = self.env["stock.warehouse.orderpoint"].search([])
        out = []
        for rule in rules:
            if warehouse_id and rule.warehouse_id.id != warehouse_id:
                continue
            forecast = rule.qty_forecast
            if forecast >= rule.product_min_qty and rule.product_min_qty:
                continue
            suggested = rule.qty_to_order if "qty_to_order" in rule._fields \
                else max((rule.product_max_qty or rule.product_min_qty) - forecast, 0.0)
            out.append({
                "orderpoint_id": rule.id,
                "product_id": rule.product_id.id,
                "product": rule.product_id.display_name,
                "forecast": forecast,
                "min": rule.product_min_qty,
                "max": rule.product_max_qty,
                "suggested_qty": suggested,
            })
        return {"warehouse_id": warehouse_id, "orderpoints": out}

    @mcp_tool(
        "lot_trace", title="Trace a lot / serial", risk="low",
        description="The move-line history of a lot or serial number - where it "
                    "came from and where it went. Read-only.",
        params=[{"name": "lot_id", "type": "integer", "required": True}])
    def lot_trace(self, lot_id):
        self._require_stock()
        lot = self.env["stock.lot"].browse(lot_id).exists()
        if not lot:
            raise UserError(self.env._("No lot / serial with id %s.", lot_id))
        moves = self.env["stock.move.line"].search(
            [("lot_id", "=", lot_id)], order="date, id")
        return {
            "lot": lot.display_name,
            "product": lot.product_id.display_name,
            "moves": moves.read(["date", "reference", "location_id", "location_dest_id",
                                 "quantity", "state", "picking_id"]),
        }
