# jiaxipera_migration

Codifies the Odoo Online Studio customizations of `jiaxipera-test2` into an
installable module, ahead of migrating the database to Odoo.sh.

## Contents

| Type | Count | Location |
|---|---|---|
| Automation Rules (`base.automation`) | 37 (installed inactive, see below) | `data/base_automation_data.xml` |
| Server Actions (`ir.actions.server`) | 37 | `data/ir_actions_server_data.xml` |
| Approval Categories (`approval.category`) | 16 | `data/approval_category_data.xml` |
| Custom Activity Types (`mail.activity.type`) | 5 | `data/mail_activity_type_data.xml` |
| Record Rules (`ir.rule`) | 2 | `security/ir_rule_data.xml` |
| Custom fields (`x_studio_*`) | 69 | `models/*.py` |
| Custom models (`x_repse`, `x_repse_tag`) | 2 | `models/x_repse.py`, `views/x_repse_views.xml` |
| View customizations on standard forms/lists/search | 33 | `views/*.xml` |
| Report customization (`purchase.report_purchaseorder_document`) | 1 | `views/purchase_report_views.xml` |

Verified against the Studio export (`customizations.zip`): all 69
`x_studio_*` fields exist on their target models, and every view
customization that places a field or changes business logic (readonly/
invisible/required states, filters, buttons, xpath moves) on a standard
form/list/search has been ported — covering `account.move`, `account.payment`,
`purchase.order`, `purchase.order.line`, `purchase.bill.line.match`,
`approval.request`, `res.partner`, `hr.employee`, `mail.activity`,
`mail.activity.type`, `product.template`, `stock.picking`, and
`stock.move.line`. Without these, ~50 of the 69 custom fields would have had
no UI to view or edit them despite existing in the database.

Also fixed while verifying (present in the Studio export but missing from the
first pass of this module):
- `x_repse` didn't inherit `mail.thread`/`mail.activity.mixin`, so the
  `<chatter/>` in its form view would have failed at runtime.
- Field defaults from `ir_default.xml` were dropped: `x_active=True` (new
  REPSE records would otherwise start archived), `x_studio_sequence=10`,
  `x_studio_sap_bill_state="Pending to post"`,
  `x_studio_approval_process="NOT STARTED"`,
  `x_studio_internal_payment_type="NORMAL TRANSFER"`. Now set as field
  `default=` values in `models/*.py`.
- The `x_repse` form/list views were missing `x_studio_contacto`,
  `x_studio_es_proveedor_de_servicios_especializados`, and the whole
  "Información" notebook page with the 10 REPSE compliance checkboxes —
  12 of the model's 19 fields had no UI. Merged into `views/x_repse_views.xml`.
- The `ir.ui.menu` structure was flattened: the Studio export nests "REPSE
  Tags" under a "Configuración personalizada" submenu of Contacts, and gives
  the "REPSE" menu `sequence="3"`. Both restored.

Excluded on purpose: 2 internal "Post Upgrade: certificate: recompute PEM
keys content" records (one `ir.actions.server`, one `ir.cron`) — these are
Odoo-platform-generated one-time maintenance jobs, not client business logic.
Zero custom `ir.cron` / `mail.template` records existed on the source server.
The Studio-authored calendar/gantt views for `x_repse` were not recreated
(low value, added fragility) — recreate by hand in Studio if actually used.
The empty qweb diff on `purchase.document_tax_totals` was a no-op in the
export and was skipped.

## Install

```
-i jiaxipera_migration
```

All 37 `base.automation` records install with `active="False"` regardless of
their state on the source server, as a deployment safety measure — nothing
starts auto-running (resetting approval entries, sending payment approvals,
etc.) until someone deliberately re-enables each rule (Settings → Technical →
Automation Rules) after the push is verified. Because
`data/base_automation_data.xml` is loaded with `noupdate="1"`, re-enabling
them in the UI is safe against future module upgrades — an upgrade won't
silently flip them back off.

On the **same** database (migrated via Odoo.sh's own DB import, not a fresh
one), the module adopts the existing `x_repse` / `x_repse_tag` tables and
`x_studio_*` columns in place — no data migration step, no data loss.

## Known follow-ups (need a human decision, not something to auto-generate)

- `approval.category` records were migrated without their `user_ids`
  (approvers) and `company_id` — those reference specific user/company
  database ids that aren't safely portable across environments. Reassign
  approvers per category after install (Settings → Technical → Approvals).
- The ported `approval.request` form view hardcodes
  `invisible="category_id not in [25]"` on `x_studio_transfer_type` — `25` is
  a database id of an `approval.category` record on the source server, not
  guaranteed to be the same id after migration. Verify which category this
  should point to post-install and adjust if needed.
- Two standalone server actions (`Fusionar solicitudes de cotización`,
  `Actualizar desde XML`) are bound as contextual buttons on Purchase Order /
  Journal Entry respectively — verify they still appear correctly in the
  action menu after install.
- `Actualizar campos nuevos One Shot` (action 1103) was a manual one-off data
  fix, not tied to any automation or cron — included for reference but not
  wired to auto-run again.
