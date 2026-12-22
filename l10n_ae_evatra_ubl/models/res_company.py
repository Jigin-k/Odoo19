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
import datetime as dt
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_ae_evatra_ubl.lib.evatra_client import (
    EVATRA_PROD_URL,
    EVATRA_STAGE_URL,
    EvatraClient,
)

_logger = logging.getLogger(__name__)

# Overlap (days) re-scanned on every import so nothing is missed at the edges;
# already-imported documents are skipped by their EVATRA invoice ID.
IMPORT_OVERLAP_DAYS = 3
IMPORT_PAGE_SIZE = 100
# Statuses that never describe a usable supplier invoice.
SKIP_INCOMING_STATUSES = {'CANCELED', 'DELETED', 'OCR_WAITING', 'OCR_WAITING_TOKEN', 'OCR_FAILED'}


class ResCompany(models.Model):
    """Extend res.company to hold EVATRA UAE E-Invoicing credentials and configuration."""
    _inherit = 'res.company'

    evatra_environment = fields.Selection(
        selection=[
            ('stage', "Stage (Testing)"),
            ('production', "Production"),
        ],
        string="Evatra Environment",
        default='stage',
        help="Select Stage (api-stage.evatrauae.com) for testing or Production (api.evatrauae.com) for live invoices.",
    )
    evatra_base_url = fields.Char(
        string="Evatra Base URL",
        compute='_compute_evatra_base_url', store=True, readonly=False,
        help="Set from the environment. Change it only if EVATRA gives you another address.",
    )
    evatra_api_key = fields.Char(
        string="Evatra API Key",
        groups='base.group_system',
        help="API key obtained from the EVATRA portal (Settings > ERP Management > API Management).",
    )
    evatra_email = fields.Char(
        string="Evatra User Email",
        help="Registered email address of the authorized system user in EVATRA portal.",
    )
    evatra_auto_submit = fields.Boolean(
        string="Submit Invoices Automatically",
        help="Send customer invoices and credit notes to EVATRA as soon as they are posted. "
             "Only invoices to companies (B2B) are sent. Failures are kept on the document, "
             "with a Retry button.",
    )
    evatra_company_id = fields.Char(
        string="Evatra Company UUID",
        help="Company UUID assigned in EVATRA (compId). Required to import vendor bills; "
             "optional for sending invoices.",
    )
    evatra_business_type = fields.Selection(
        selection=[
            ('B2B', "B2B - Business to Business"),
            ('B2C', "B2C - Business to Consumer"),
            ('B2G', "B2G - Business to Government"),
        ],
        string="Evatra Default Business Type",
        default='B2B',
        help="Default transaction business classification for submitted documents.",
    )

    evatra_import_enabled = fields.Boolean(
        string="Import Incoming Supplier Invoices",
        help="Periodically fetch invoices and credit notes received in EVATRA "
             "and create them as draft vendor bills / refunds.",
    )
    evatra_purchase_journal_id = fields.Many2one(
        comodel_name='account.journal',
        string="Evatra Vendor Bills Journal",
        domain="[('type', '=', 'purchase'), ('company_id', 'in', [id, False])]",
        help="Journal used for vendor bills created from EVATRA. Defaults to the first purchase journal.",
    )
    evatra_import_from_date = fields.Date(
        string="Import Invoices Received From",
        help="Only documents received on or after this date are imported the first time. "
             "Defaults to today when import is first switched on.",
    )
    evatra_last_import_date = fields.Date(
        string="Last Successful Import",
        readonly=True, copy=False,
    )

    @api.depends('evatra_environment')
    def _compute_evatra_base_url(self):
        for company in self:
            company.evatra_base_url = (
                EVATRA_PROD_URL if company.evatra_environment == 'production' else EVATRA_STAGE_URL)

    def _evatra_get_client(self):
        """Return an EvatraClient configured with this company's credentials."""
        self.ensure_one()
        # The API key is restricted to base.group_system; read it with sudo so
        # accountants can submit / import without being administrators.
        company = self.sudo()
        return EvatraClient(
            base_url=company.evatra_base_url,
            api_key=company.evatra_api_key,
            email=company.evatra_email,
            company_id=company.evatra_company_id,
        )

    # ------------------------------------------------------------------
    # Incoming supplier invoices
    # ------------------------------------------------------------------

    def _evatra_get_purchase_journal(self):
        """Return the journal used for imported vendor bills."""
        self.ensure_one()
        journal = self.evatra_purchase_journal_id
        if not journal:
            journal = self.env['account.journal'].search([
                *self.env['account.journal']._check_company_domain(self),
                ('type', '=', 'purchase'),
            ], limit=1)
        if not journal:
            raise UserError(_("No purchase journal found for %(company)s.", company=self.display_name))
        return journal

    def _evatra_import_incoming(self):
        """Fetch incoming documents from EVATRA and create draft vendor bills.

        :return: dict with counts: created, skipped, failed, errors (list of str)
        """
        self.ensure_one()
        company = self
        if not company.evatra_company_id:
            raise UserError(_(
                "Set the Evatra Company UUID for %(company)s before importing incoming invoices.",
                company=company.display_name))
        client = company._evatra_get_client()
        journal = company._evatra_get_purchase_journal()
        Document = self.env['evatra.document']
        Move = self.env['account.move'].with_company(company)

        today = fields.Date.context_today(self)
        if company.evatra_last_import_date:
            start = company.evatra_last_import_date - dt.timedelta(days=IMPORT_OVERLAP_DAYS)
        else:
            start = company.evatra_import_from_date or today
        result = {'created': 0, 'skipped': 0, 'failed': 0, 'errors': []}

        page = 0  # EVATRA numbers the result pages from 0
        seen = 0
        while True:
            res = client.search_documents({
                "companyId": company.evatra_company_id,
                "documentType": "INCOMING",
                "startDate": start.isoformat(),
                "endDate": today.isoformat(),
                "page": page,
                "size": IMPORT_PAGE_SIZE,
            })
            invoices = (res or {}).get('invoiceList') or []
            total = (res or {}).get('totalCount') or 0
            for summary in invoices:
                seen += 1
                evatra_id = summary.get('id')
                if not evatra_id:
                    continue
                if (summary.get('documentType') or 'INCOMING') != 'INCOMING' \
                        or (summary.get('status') or '').upper() in SKIP_INCOMING_STATUSES:
                    result['skipped'] += 1
                    continue
                if Document.search_count([
                    ('company_id', '=', company.id),
                    ('direction', '=', 'incoming'),
                    ('evatra_invoice_id', '=', evatra_id),
                ], limit=1):
                    result['skipped'] += 1
                    continue
                try:
                    with self.env.cr.savepoint():
                        Move._evatra_create_bill_from_incoming(client, journal, summary)
                    result['created'] += 1
                except Exception as exc:  # keep importing the other documents
                    _logger.warning("EVATRA: could not import incoming document %s: %s", evatra_id, exc)
                    result['failed'] += 1
                    result['errors'].append(_(
                        "%(number)s from %(supplier)s: %(error)s",
                        number=summary.get('invoiceNumber') or evatra_id,
                        supplier=summary.get('supplierName') or '?',
                        error=str(exc),
                    ))
            if not invoices or seen >= total or len(invoices) < IMPORT_PAGE_SIZE:
                break
            page += 1

        # Only move the window forward when everything in it was handled, so a
        # failed document is retried on the next run.
        if not result['failed']:
            company.evatra_last_import_date = today
        return result

    def _evatra_action_import_incoming(self):
        """Run the import now and return a notification action with the result."""
        self.ensure_one()
        res = self._evatra_import_incoming()
        message = _("%(created)s new vendor bill(s) created, %(skipped)s already imported or skipped.",
                    created=res['created'], skipped=res['skipped'])
        if res['failed']:
            message += "\n" + _("%(n)s failed:", n=res['failed']) + "\n" + "\n".join(res['errors'][:10])
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("EVATRA Import"),
                'message': message,
                'type': 'warning' if res['failed'] else 'success',
                'sticky': bool(res['failed']),
            },
        }

    @api.model
    def _cron_evatra_import_incoming(self):
        """Scheduled action: import incoming supplier invoices for every enabled company."""
        companies = self.sudo().search([
            ('evatra_import_enabled', '=', True),
            ('evatra_api_key', '!=', False),
            ('evatra_company_id', '!=', False),
        ])
        self.env['ir.cron']._commit_progress(remaining=len(companies))
        for company in companies:
            try:
                res = company.with_company(company)._evatra_import_incoming()
                _logger.info("EVATRA import for %s: %s created, %s skipped, %s failed",
                             company.name, res['created'], res['skipped'], res['failed'])
                self.env['ir.cron']._commit_progress(1)
            except Exception:
                self.env.cr.rollback()
                _logger.exception("EVATRA import failed for company %s", company.name)
