# -*- coding: utf-8 -*-
###############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    This program is under the terms of the Odoo Proprietary License v1.0(OPL-1)
#    It is forbidden to publish, distribute, sublicense, or sell copies of the
#    Software or modified copies of the Software.
#
#    THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
#    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
#    FITNESS FOR A PARTICULAR PURPOSE AND NON INFRINGEMENT. IN NO EVENT SHALL
#    THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,DAMAGES OR OTHER
#    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,ARISING
#    FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
#    DEALINGS IN THE SOFTWARE.
#
###############################################################################
{
    'name': "UAE E-Invoicing - EVATRA",
    'countries': ['ae'],
    'version': '19.0.1.2.0',
    'category': 'Accounting/Localizations/EDI',
    'summary': "Submit UAE Peppol e-invoices and credit notes to the EVATRA platform with status tracking and PDF/XML retrieval",
    'description': """
    UAE E-Invoicing - EVATRA
    ========================

    A standalone connector to the EVATRA (evatra.com / HAMT Infotech) E-Invoicing platform
    for UAE Peppol PINT compliance:

    * Submit customer invoices and credit notes to EVATRA as PINT AE UBL JSON.
    * Uses EVATRA API authentication (/auth/login) with API Key and user email to obtain JWT access token.
    * Button "Submit to Evatra" on posted customer invoices and credit notes.
    * Asynchronous document submission with real-time tracking (trackingId) and automatic status polling.
    * Retrieves generated PDF and XML files from EVATRA and attaches them to the invoice.
    * Multi-company support with Stage and Production environment configuration.
    """,
    'author': 'Cybrosys Techno Solutions',
    'company': 'Cybrosys Techno Solutions',
    'maintainer': 'Cybrosys Techno Solutions',
    'website': 'https://www.cybrosys.com',
    'depends': ['l10n_ae_ubl_pint'],
    'data': [
        'security/ir.model.access.csv',
        'security/l10n_ae_evatra_security.xml',
        'data/ir_cron.xml',
        'views/l10n_ae_evatra_document_views.xml',
        'views/account_move_views.xml',
        'views/res_company_views.xml',
        'views/res_partner_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'images': ['static/description/banner.jpg'],
    'license': 'OPL-1',
    'installable': True,
    'auto_install': False,
    'application': False,
}
