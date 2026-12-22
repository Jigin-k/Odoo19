.. image:: https://img.shields.io/badge/license-OPL--1-red.svg
    :target: https://www.odoo.com/documentation/19.0/legal/licenses.html
    :alt: License: OPL-1

UAE E-Invoicing - EVATRA (XML)
==============================
Sends Odoo's UAE PINT AE XML to the EVATRA e-invoicing platform, follows the
status of each document, and imports supplier e-invoices as draft vendor bills.

Features
--------
* Submit posted customer invoices and credit notes.
* Missing mandatory data is listed before anything is sent.
* Status tracking, with a scheduled check every 30 minutes.
* Download of the PDF and XML files.
* Optional hourly import of supplier invoices and credit notes.
* Separate credentials per company, stage and production environments.

Requirements
------------
* An EVATRA account with an API key.
* The Odoo module ``l10n_ae_ubl_pint`` (installed automatically) and the Python
  library ``phonenumbers``.

Installing on a large database
------------------------------
If Peppol (``account_peppol``) is not installed yet, run this SQL before
installing, so that Peppol does not compute a status for every journal entry::

    ALTER TABLE account_move ADD COLUMN IF NOT EXISTS peppol_move_state varchar;

Configuration
-------------
1. Settings > Accounting > EVATRA: environment, API key, user email, then
   *Test Connection*. The Company UUID is needed to import vendor bills.
2. Company and UAE customers: street, city, Emirate, TRN, Registration
   Identifier and type, and Authority Name for a trade licence.
3. Invoices paid by transfer: set the Recipient Bank.
4. Taxes use Odoo's standard e-invoicing category and exemption reason.
5. Credit notes: set the Credit Note Reason.

Not covered
-----------
* Sending vendor bills, including self-billing.
* Accepting or rejecting a received invoice.
* Matching received bills to purchase orders.

Moving from l10n_ae_evatra
--------------------------
Settings, partner values and document history are copied at installation.
Uninstall ``l10n_ae_evatra`` afterwards so invoices cannot be sent twice.

Company
-------
* `Cybrosys Techno Solutions <https://cybrosys.com/>`__

License
-------
Odoo Proprietary License v1.0 (OPL-1)

Credits
-------
Developer: (V19) Cybrosys Techno Solutions, Contact: odoo@cybrosys.com

Contacts
--------
* Mail Contact: odoo@cybrosys.com
* Website: https://cybrosys.com

Further information
===================
HTML Description: `<static/description/index.html>`__
