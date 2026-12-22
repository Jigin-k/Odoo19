from odoo import api, fields, models


class StockWarehouse(models.Model):
    _inherit = "stock.warehouse"

    shopify_location_id = fields.Char(
        string="Shopify Location ID",
        index=True,
        copy=False,
        help="ID of the Shopify location whose stock this warehouse "
        "reports to Shopify via product.product.shopify_stock_snapshot(). "
        "Leave empty for warehouses that should not be exposed to Shopify.",
    )

    @api.model
    def shopify_auto_map_location(self, shopify_shop, shopify_location_ids):
        """Map a Shopify location to an Odoo warehouse automatically,
        but only when doing so is genuinely unambiguous - exactly one
        Odoo warehouse exists, exactly one Shopify location was passed,
        and that warehouse isn't already mapped to something else.

        Anything with more than one of either is a real business
        decision only a human should make: guessing wrong here would
        silently start syncing stock to or from the wrong physical
        location, which is worse than asking for one manual field to be
        filled in. This exists purely to remove that manual step for the
        common single-warehouse, single-location case - it deliberately
        does not try to be smarter than that.
        """
        warehouses = self.sudo().search([])
        if len(warehouses) != 1:
            return {
                "action": "skipped",
                "reason": "multiple_warehouses",
                "warehouse_count": len(warehouses),
            }
        if len(shopify_location_ids) != 1:
            return {
                "action": "skipped",
                "reason": "multiple_locations",
                "location_count": len(shopify_location_ids),
            }

        warehouse = warehouses
        shopify_location_id = shopify_location_ids[0]
        if warehouse.shopify_location_id:
            already_correct = warehouse.shopify_location_id == shopify_location_id
            return {
                "action": "skipped",
                "reason": "already_mapped" if already_correct else "already_mapped_different",
                "id": warehouse.id,
            }

        warehouse.write({"shopify_location_id": shopify_location_id})
        return {
            "action": "mapped",
            "id": warehouse.id,
            "shopify_location_id": shopify_location_id,
        }
