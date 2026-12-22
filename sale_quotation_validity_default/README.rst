Sales Quotation Validity Default
================================

Live coding exercise
--------------------

Set a new quotation's expiration date from the company's configured quotation
validity period. Keep dates explicitly provided by the caller and support
batch creation through ``@api.model_create_multi``.

Configuration
-------------

Odoo Sales already provides the company-specific ``Default Quotation Validity``
setting under Sales settings, with a default of 30 days. This addon uses that
setting and does not introduce a duplicate configuration field.

An explicit ``validity_date`` value, including ``False``, is preserved. A
setting of 0 leaves the expiration date unset, matching the standard Odoo
behavior.
