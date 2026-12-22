# -*- coding: utf-8 -*-
import secrets

# model -> (report xmlid, default template body, category)
DOC_SEEDS = {
    "sale.order": (
        "sale.action_report_saleorder",
        "Hi {{1}}, your order {{2}} is attached.",
        "utility",
    ),
    "account.move": (
        "account.account_invoices",
        "Hi {{1}}, invoice {{2}} is attached.",
        "utility",
    ),
    "purchase.order": (
        "purchase.action_report_purchase_order",
        "Hi {{1}}, our PO {{2}} is attached.",
        "utility",
    ),
    "stock.picking": (
        "stock.action_report_delivery",
        "Hi {{1}}, delivery {{2}} is on its way.",
        "utility",
    ),
}


def post_init_hook(env):
    """Ensure every existing account has a verify token and seed one default
    template per installed document app (no-op the first time the module is
    installed, since no accounts/templates exist yet)."""
    for acc in env["wacloud.account"].search([("webhook_verify_token", "=", False)]):
        acc.webhook_verify_token = secrets.token_urlsafe(24)

    Template = env["wacloud.template"]
    IrModel = env["ir.model"]
    for model_name, (report_xmlid, body, category) in DOC_SEEDS.items():
        if model_name not in env:
            continue
        report = env.ref(report_xmlid, raise_if_not_found=False)
        if not report or report._name != "ir.actions.report":
            continue
        if Template.search_count([("template_name", "=", f"default_{model_name.replace('.', '_')}")]):
            continue
        model = IrModel._get(model_name)
        account = env["wacloud.account"].search([], limit=1)
        if not account:
            continue
        Template.create({
            "name": f"Default: {model.name}",
            "template_name": f"default_{model_name.replace('.', '_')}",
            "account_id": account.id,
            "lang_code": "en_US",
            "category": category,
            "model_id": model.id,
            "report_id": report.id,
            "header_type": "document",
            "body_text": body,
            "meta_status": "draft",
        })
