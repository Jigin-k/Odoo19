# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    service_reception_ids = fields.One2many(
        "purchase.service.reception", "purchase_order_id", string="Service Receptions"
    )
    service_reception_count = fields.Integer(compute="_compute_service_reception_count")
    has_service_lines = fields.Boolean(compute="_compute_has_service_lines")

    @api.depends("order_line.product_id.type", "order_line.display_type")
    def _compute_has_service_lines(self):
        for order in self:
            order.has_service_lines = any(order._get_service_lines())

    @api.depends("service_reception_ids")
    def _compute_service_reception_count(self):
        for order in self:
            order.service_reception_count = len(order.service_reception_ids)

    def _get_service_lines(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda l: not l.display_type and l.product_id.type == "service"
        )

    def _get_service_lines_to_receive(self):
        self.ensure_one()
        return self._get_service_lines().filtered(
            lambda l: l.product_qty - l.qty_received > 0
        )

    def button_approve(self, force=False):
        res = super().button_approve(force=force)
        for order in self:
            if order.state == "purchase":
                order._create_service_reception(silent=True)
        return res

    def _create_service_reception(self, silent=False):
        self.ensure_one()
        lines = self._get_service_lines_to_receive()
        if not lines:
            if not silent:
                raise UserError(_("All service lines on this order have already been fully received."))
            return self.env["purchase.service.reception"]
        return self.env["purchase.service.reception"].create({
            "purchase_order_id": self.id,
            "line_ids": [
                (0, 0, {
                    "purchase_line_id": line.id,
                    "quantity": line.product_qty - line.qty_received,
                })
                for line in lines
            ],
        })

    def action_create_service_reception(self):
        self.ensure_one()
        reception = self._create_service_reception(silent=False)
        return {
            "type": "ir.actions.act_window",
            "name": _("Service Reception"),
            "res_model": "purchase.service.reception",
            "view_mode": "form",
            "res_id": reception.id,
        }

    def action_view_service_receptions(self):
        self.ensure_one()
        action = {
            "type": "ir.actions.act_window",
            "name": _("Service Receptions"),
            "res_model": "purchase.service.reception",
            "context": {"default_purchase_order_id": self.id},
        }
        if self.service_reception_count == 1:
            action.update({
                "view_mode": "form",
                "res_id": self.service_reception_ids.id,
            })
        else:
            action.update({
                "view_mode": "list,form",
                "domain": [("purchase_order_id", "=", self.id)],
            })
        return action
