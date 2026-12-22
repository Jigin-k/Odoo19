# -*- coding: utf-8 -*-
{
    "name": "Purchase Service Reception",
    "summary": "Dedicated reception workflow for purchasing service products, "
                "without generating inventory receipts.",
    "description": """
Purchase Service Reception
===========================

Service products purchased through Purchase Orders no longer need to be
tracked as inventory receipts. This module adds a dedicated "Service
Reception" document that lets buyers confirm that a purchased service was
actually rendered before it can be billed, mirroring the way stock pickings
control billing for goods, but without touching inventory.

Key features:

* A Service Reception is automatically drafted when a Purchase Order with
  service lines is confirmed.
* Buyers can also create additional Service Receptions manually, to support
  partial / recurring services (e.g. monthly maintenance contracts).
* Confirming a Service Reception sets the received quantity on the related
  Purchase Order lines, unlocking vendor billing for "delivered quantities"
  policies.
* A smart button on the Purchase Order gives quick access to all related
  Service Receptions.
""",
    "version": "19.0.1.0.0",
    "category": "Purchases",
    "author": "Jiaxipera",
    "license": "OPL-1",
    "depends": [
        "purchase",
    ],
    "data": [
        "security/ir.model.access.csv",
        "data/purchase_service_reception_data.xml",
        "views/purchase_service_reception_views.xml",
        "views/purchase_order_views.xml",
    ],
    "installable": True,
    "application": False,
}
