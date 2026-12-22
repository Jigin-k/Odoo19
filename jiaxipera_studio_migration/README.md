# Jiaxipera Studio Migration

This module was generated from the provided Odoo Studio customization export.

Included:
- Custom Studio fields converted to Python fields
- REPSE and REPSE Tags custom models
- Studio views, actions and menus
- Access rights for REPSE models

Not included:
- Automation Rules (`base.automation`)
- Server Actions (`ir.actions.server`)
- Scheduled Actions (`ir.cron`)

Those records were not present in the provided Studio export ZIP and must be reviewed directly from the migrated database.

Install this first in a staging database and verify all inherited views against the exact Odoo 19 build. Some view external IDs may differ depending on installed apps/localization.
