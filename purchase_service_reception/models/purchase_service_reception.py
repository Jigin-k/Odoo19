# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.float_utils import float_compare, float_is_zero


class PurchaseServiceReception(models.Model):
    _name = "purchase.service.reception"
    _description = "Purchase Service Reception"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    name = fields.Char(default="New", copy=False, readonly=True, tracking=True)
    purchase_order_id = fields.Many2one(
        "purchase.order",
        string="Purchase Order",
        required=True,
        ondelete="cascade",
        tracking=True,
        index=True,
    )
    partner_id = fields.Many2one(
        related="purchase_order_id.partner_id", string="Vendor", store=True
    )
    company_id = fields.Many2one(
        related="purchase_order_id.company_id", store=True
    )
    currency_id = fields.Many2one(related="purchase_order_id.currency_id")
    date = fields.Date(
        string="Reception Date",
        default=fields.Date.context_today,
        required=True,
        tracking=True,
    )
    note = fields.Text(string="Notes")
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("confirmed", "Confirmed"),
            ("cancel", "Cancelled"),
        ],
        default="draft",
        required=True,
        copy=False,
        tracking=True,
    )
    line_ids = fields.One2many(
        "purchase.service.reception.line", "reception_id", string="Service Lines", copy=True
    )
    line_count = fields.Integer(compute="_compute_line_count")

    @api.depends("line_ids")
    def _compute_line_count(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "purchase.service.reception"
                ) or "New"
        return super().create(vals_list)

    def action_confirm(self):
        for rec in self:
            if rec.state != "draft":
                continue
            lines_to_apply = rec.line_ids.filtered(
                lambda l: not float_is_zero(l.quantity, precision_rounding=l.product_uom_id.rounding or 0.01)
            )
            if not lines_to_apply:
                raise UserError(_("Add a received quantity on at least one line before confirming."))
            for line in lines_to_apply:
                if float_compare(line.quantity, 0, precision_rounding=line.product_uom_id.rounding or 0.01) < 0:
                    raise UserError(_("Received quantities cannot be negative."))
                line._apply_to_purchase_line()
            rec.state = "confirmed"

    def action_cancel(self):
        for rec in self:
            if rec.state == "confirmed":
                for line in rec.line_ids:
                    line._revert_from_purchase_line()
            rec.state = "cancel"

    def action_draft(self):
        for rec in self:
            if rec.state == "confirmed":
                for line in rec.line_ids:
                    line._revert_from_purchase_line()
            rec.state = "draft"

    def unlink(self):
        for rec in self:
            if rec.state == "confirmed":
                raise UserError(_("You cannot delete a confirmed Service Reception. Cancel it first."))
        return super().unlink()


class PurchaseServiceReceptionLine(models.Model):
    _name = "purchase.service.reception.line"
    _description = "Purchase Service Reception Line"

    reception_id = fields.Many2one(
        "purchase.service.reception", required=True, ondelete="cascade", index=True
    )
    reception_state = fields.Selection(related="reception_id.state")
    purchase_order_id = fields.Many2one(
        related="reception_id.purchase_order_id", store=True
    )
    purchase_line_id = fields.Many2one(
        "purchase.order.line",
        string="Order Line",
        required=True,
        ondelete="cascade",
        domain="[('order_id', '=', purchase_order_id), ('product_id.type', '=', 'service'), ('display_type', '=', False)]",
    )
    product_id = fields.Many2one(related="purchase_line_id.product_id", store=True)
    product_uom_id = fields.Many2one(related="purchase_line_id.product_uom_id", store=True)
    product_qty = fields.Float(
        related="purchase_line_id.product_qty", string="Ordered Qty"
    )
    qty_received_before = fields.Float(
        string="Already Received",
        compute="_compute_qty_received_before",
        help="Quantity already received on the order line before this reception is confirmed.",
    )
    quantity = fields.Float(string="Quantity Received Now", digits="Product Unit")

    @api.depends("purchase_line_id", "purchase_line_id.qty_received")
    def _compute_qty_received_before(self):
        for line in self:
            qty_received = line.purchase_line_id.qty_received or 0.0
            if line.reception_state == "confirmed":
                qty_received -= line.quantity
            line.qty_received_before = qty_received

    @api.onchange("purchase_line_id")
    def _onchange_purchase_line_id(self):
        for line in self:
            if line.purchase_line_id:
                remaining = line.purchase_line_id.product_qty - line.purchase_line_id.qty_received
                line.quantity = remaining if remaining > 0 else 0.0

    def _apply_to_purchase_line(self):
        self.ensure_one()
        po_line = self.purchase_line_id
        po_line.qty_received = po_line.qty_received + self.quantity

    def _revert_from_purchase_line(self):
        self.ensure_one()
        po_line = self.purchase_line_id
        po_line.qty_received = max(po_line.qty_received - self.quantity, 0.0)
