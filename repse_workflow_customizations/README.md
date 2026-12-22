# REPSE Workflow Customizations — Odoo 19 package

This module repackages the Studio customizations exported from the client's
Odoo 18 Online test database, so they can be installed on the Odoo 19 SH
instance.

## What was checked before packaging

- All XML files parse without errors.
- No deprecated `attrs="..."` / `states="..."` view syntax found (these were
  removed in Odoo 17, so the Odoo 18 export was already clean).
- All list views already use the `<list>` root tag, not the old `<tree>` tag
  (Odoo 19 requires `<list>`).
- No kanban views use the old `<kanban-box>` tag (Odoo 19 requires `<card>`).
- No references to fields renamed in 19 (e.g. `tax_id` → `tax_ids`,
  `product_uom` → `product_uom_id`).
- Access rules only reference standard groups (`base.group_system`,
  `base.group_user`).
- Custom fields target standard/enterprise models that still exist in 19:
  `account.move`, `account.payment`, `approval.request`, `hr.employee`,
  `mail.activity`, `purchase.order`, `purchase.order.line`, `res.partner`.

## Before you install on Odoo 19

1. **Third-party dependency `pos_settle_due`** — this is not a core Odoo
   module, it's a third-party app that must already be installed on the
   Odoo 19 SH instance (and updated for v19 by its vendor) or this module
   will fail to install. Confirm with the client which vendor/app this is,
   and get the v19-compatible build before go-live.
2. **`purchase_requisition`, `ai`, `approvals`, `web_grid`, `web_hierarchy`,
   `web_studio`** — these are Odoo enterprise apps. Confirm the client's
   Odoo 19 SH subscription includes the same apps enabled on Odoo 18,
   otherwise remove/adjust the corresponding customizations first.
3. Install this module on a **staging/duplicate** Odoo 19 SH database first,
   not directly on production.
4. After install, open each customized view (REPSE, REPSE Tags, and the
   inherited views on Purchase Order, Account Move/Payment, Approvals,
   Employee, Contacts) and confirm nothing renders broken — Studio-inherited
   xpaths can silently fail to apply if the underlying Odoo 19 base view
   structure shifted, even though the customization module itself installs
   without error.
5. Re-check any automated actions / approval workflows manually end-to-end
   (this export only contains the studio-generated Model/Field/View/Action/
   Menu/Access/Default data — if there are separate Studio *Automation Rules*
   or *Approval Workflow* records tied to `base.automation` / mail templates,
   confirm they were included in your original Studio export; they weren't
   present in the file you supplied).

## Structure

```
repse_workflow_customizations/
├── __init__.py
├── __manifest__.py
├── data/
│   ├── ir_model.xml            # x_repse, x_repse_tag models
│   ├── ir_model_fields.xml     # custom fields on core + custom models
│   ├── ir_ui_view.xml          # custom + inherited views
│   ├── ir_actions_act_window.xml
│   ├── ir_ui_menu.xml
│   ├── ir_model_access.xml
│   └── ir_default.xml
└── README.md
```
