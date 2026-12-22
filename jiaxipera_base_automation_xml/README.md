# Jiaxipera Automation Rules Migration

This module recreates the exported Studio Automation Rules as normal XML records:

- `base.automation` records for automation rules
- `ir.actions.server` records for the Python code actions

Total automation rules exported: 36

## Notes

- Triggers exported as **On create** are mapped to `on_create`.
- Triggers exported as **On create and edit** are mapped to `on_create_or_write`.
- Triggers exported as **State is set to** and **On archived** are mapped to `on_write` because the export did not include the specific trigger field/filter domain.
- The date-based rule is mapped to `on_time` using `invoice_date_due` with `-5 days` based on the rule name/code.

Please test in Odoo.sh staging and adjust domains/trigger fields if required.
