## Module <l10n_ae_evatra>

#### 22.10.2026
#### Version 19.0.1.0.0
#### ADD

- Initial commit for UAE E-Invoicing - EVATRA

#### 17.12.2026
#### Version 19.0.1.1.0
#### UPDT

- JSON payload is built from Odoo's PINT AE data (registration identifier, authority name, emirate, VAT category, item and price details). Depends on l10n_ae_ubl_pint.
- Company UUID is required; a random one is no longer generated.
- The API key is no longer stored with the sent payload, and is removed from earlier records.
- Accountants without administrator rights can submit.
- A document that is pending, processing or completed cannot be submitted again.
- Fixed the PDF/XML download and the developer mode error on the document form.

#### 17.12.2026
#### Version 19.0.1.2.0
#### UPDT

- Removed the job that backfilled existing invoices.
