.. image:: https://img.shields.io/badge/license-OPL--1-red.svg
    :target: https://www.odoo.com/documentation/16.0/legal/licenses.html#odoo-apps
    :alt: License: OPL-1

UAE E-Invoicing - EVATRA
==========================
* UAE E-Invoicing - EVATRA

Configuration
=============
1. Go to Accounting > Configuration > Settings.
2. Locate the EVATRA E-Invoice (UAE) section.
3. Select the environment (Stage / Production).
4. Enter your API Key and User Email (obtained from EVATRA portal: Settings > ERP Management > API Management).
5. Enter your Company UUID (compId).
6. Click Test Connection to confirm connectivity.

License
-------
Odoo Proprietary License v1.0 (OPL-1)
(https://www.odoo.com/documentation/16.0/legal/licenses.html#odoo-apps)

Company
-------
* `Cybrosys Techno Solutions <https://cybrosys.com/>`__

Credits
-------
* Developer: (V19) Mihna T,
  Contact: odoo@cybrosys.com

Contacts
--------
* Mail Contact : odoo@cybrosys.com

Bug Tracker
-----------
Bugs are tracked on GitHub Issues. In case of trouble, please check there if your issue has already been reported.

Maintainer
==========
.. image:: https://cybrosys.com/images/logo.png
   :target: https://cybrosys.com

This module is maintained by Cybrosys Technologies.

For support and more information, please visit `Our Website <https://cybrosys.com/>`__

Further information
===================
HTML Description: `<static/description/index.html>`__


Installing on a large database
------------------------------
If Peppol (account_peppol) is not installed yet, run this SQL before installing
or upgrading this module. It stops Peppol from computing a status for every
existing journal entry::

    ALTER TABLE account_move ADD COLUMN IF NOT EXISTS peppol_move_state varchar;
