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
import base64
import json

from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError
from odoo.tools import sql

PAYMENT_MEANS_CODE_SELECTION = [
    ('10', "10 - Cash payment"),
    ('30', "30 - Credit transfer (bank wire)"),
    ('42', "42 - Payment to bank account"),
    ('48', "48 - Bank card or credit card"),
    ('49', "49 - Direct debit"),
    ('57', "57 - Standing order / bank mandate"),
    ('97', "97 - Clearing between trading partners"),
]

# Stored computed columns created empty at install (no full-table recompute);
# existing invoices are filled when they are submitted.
EVATRA_MOVE_COLUMNS = [
    ('evatra_business_type', 'varchar'),
    ('evatra_buyer_reference', 'varchar'),
    ('evatra_original_invoice_reference', 'varchar'),
    ('evatra_original_invoice_date', 'date'),
]


class AccountMove(models.Model):
    """Submit UAE customer invoices and credit notes to EVATRA as PINT AE XML."""
    _inherit = 'account.move'

    evatra_document_ids = fields.One2many(
        comodel_name='evatra.document', inverse_name='move_id', string="EVATRA Documents")
    evatra_document_count = fields.Integer(compute='_compute_evatra_document_count')
    evatra_state = fields.Selection(related='evatra_document_ids.state', string="EVATRA Status")
    evatra_tracking_id = fields.Char(related='evatra_document_ids.tracking_id', string="EVATRA Tracking ID")

    evatra_business_type = fields.Selection(
        selection=[('B2B', "B2B"), ('B2C', "B2C"), ('B2G', "B2G")],
        string="Evatra Business Type",
        compute='_compute_evatra_business_type', store=True, readonly=False, copy=False,
    )
    evatra_buyer_reference = fields.Char(
        string="Evatra Buyer Reference", compute='_compute_evatra_buyer_reference',
        store=True, readonly=False, copy=False,
        help="Purchase order or buyer reference, sent as BuyerReference in the XML.",
    )
    evatra_payment_means_code = fields.Selection(
        selection=PAYMENT_MEANS_CODE_SELECTION, string="Evatra Payment Means Code", copy=False,
        help="Leave empty to let Odoo decide from the payment method and the recipient bank.",
    )
    evatra_original_invoice_reference = fields.Char(
        string="Evatra Original Invoice Reference",
        compute='_compute_evatra_original_invoice_reference', store=True, readonly=False, copy=False,
        help="For a credit note that is not linked to an invoice in Odoo.",
    )
    evatra_original_invoice_date = fields.Date(
        string="Evatra Original Invoice Date",
        compute='_compute_evatra_original_invoice_date', store=True, readonly=False, copy=False,
    )

    @api.model
    def get_views(self, views, options=None):
        """Offer the EVATRA bill import in the Actions menu of vendor bills only."""
        res = super().get_views(views, options)
        if self.env.context.get('default_move_type') in ('in_invoice', 'in_refund'):
            return res
        action = self.env.ref('l10n_ae_evatra_ubl.action_evatra_import_incoming', raise_if_not_found=False)
        for view in res['views'].values():
            toolbar = view.get('toolbar')
            if action and toolbar and toolbar.get('action'):
                toolbar['action'] = [vals for vals in toolbar['action'] if vals['id'] != action.id]
        return res

    def _auto_init(self):
        """Create the stored computed columns empty so installation does not recompute every move."""
        for column, column_type in EVATRA_MOVE_COLUMNS:
            if not sql.column_exists(self.env.cr, 'account_move', column):
                sql.create_column(self.env.cr, 'account_move', column, column_type)
        return super()._auto_init()

    @api.depends('evatra_document_ids')
    def _compute_evatra_document_count(self):
        for move in self:
            move.evatra_document_count = len(move.evatra_document_ids)

    @api.depends('partner_id')  # not on the company default: it would rewrite every invoice
    def _compute_evatra_business_type(self):
        for move in self:
            if not move.partner_id.commercial_partner_id.is_company:
                move.evatra_business_type = 'B2C'
            else:
                move.evatra_business_type = move.company_id.evatra_business_type or 'B2B'

    @api.depends('ref', 'name')
    def _compute_evatra_buyer_reference(self):
        for move in self:
            if not move.evatra_buyer_reference:
                move.evatra_buyer_reference = move.ref or move.name or ""

    @api.depends('reversed_entry_id')
    def _compute_evatra_original_invoice_reference(self):
        for move in self:
            if move.reversed_entry_id and not move.evatra_original_invoice_reference:
                move.evatra_original_invoice_reference = move.reversed_entry_id.name

    @api.depends('reversed_entry_id')
    def _compute_evatra_original_invoice_date(self):
        for move in self:
            if move.reversed_entry_id and not move.evatra_original_invoice_date:
                move.evatra_original_invoice_date = move.reversed_entry_id.invoice_date

    def _evatra_compute_missing(self):
        self._compute_evatra_business_type()
        self._compute_evatra_buyer_reference()
        self._compute_evatra_original_invoice_reference()
        self._compute_evatra_original_invoice_date()

    # ------------------------------------------------------------------
    # Hooks into Odoo's PINT AE builder
    # ------------------------------------------------------------------

    def l10n_ae_get_payment_means_details(self):
        self.ensure_one()
        code = self.evatra_payment_means_code
        if code:
            name = dict(PAYMENT_MEANS_CODE_SELECTION)[code].split(' - ', 1)[1]
            return int(code), name
        return super().l10n_ae_get_payment_means_details()

    def _l10n_ae_get_predefined_buyer_endpoint(self):
        endpoint = super()._l10n_ae_get_predefined_buyer_endpoint()
        # Peppol status is managed through EVATRA here, not verified by Odoo.
        # Deemed Supply (9900000097) applies whoever the buyer is.
        if endpoint != '9900000097' and self.commercial_partner_id.evatra_is_peppol:
            return False
        return endpoint

    # ------------------------------------------------------------------
    # Submission
    # ------------------------------------------------------------------

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        if not self.env.context.get('evatra_skip_auto_submit'):
            posted._evatra_queue_auto_submit()
        return posted

    def _evatra_queue_auto_submit(self):
        """Queue the posted invoices and credit notes of companies that submit automatically.

        Nothing is sent from here: the call to EVATRA could be slow or fail, and the posting
        must not wait for it nor be undone by it. The queue is sent just after this transaction
        is saved, and a scheduled action sends whatever that missed. Only companies as
        customers are queued (B2C is out of scope), and only documents never sent.
        """
        moves = self.filtered(lambda move: (
            move.move_type in ('out_invoice', 'out_refund')
            and move.country_code == 'AE'
            and move.company_id.evatra_auto_submit
            and move.commercial_partner_id.is_company
            and not move.evatra_document_ids
        ))
        if not moves:
            return
        documents = self.env['evatra.document'].sudo().create([{
            'move_id': move.id,
            'company_id': move.company_id.id,
            'queued': True,
        } for move in moves])
        # Sent as soon as this posting is saved; the scheduled action is only the safety net.
        doc_ids = documents.ids
        self.env.cr.postcommit.add(
            lambda: self.env['evatra.document']._submit_queued_after_commit(doc_ids))

    def _evatra_get_receiver_emails(self):
        """Valid, plain addresses for EVATRA's `receiverEmails`.

        An Odoo email field may hold several addresses or the "Name <address>" form,
        which EVATRA rejects as an invalid email format.
        """
        self.ensure_one()
        for raw in (self.partner_id.email, self.commercial_partner_id.email, self.company_id.email):
            emails = list(dict.fromkeys(tools.email_normalize_all(raw or "")))
            if emails:
                return emails
        return []

    def _evatra_generate_xml(self):
        """Return the PINT AE XML of the invoice, or raise listing what is missing."""
        self.ensure_one()
        builder = self.env['account.edi.xml.pint_ae']
        company_partner = self.company_id.partner_id.commercial_partner_id
        errors = []
        for record in (self, company_partner, self.commercial_partner_id):
            errors += [error['message'] for error in record._l10n_ae_pint_get_errors()]
        for line in self.invoice_line_ids.filtered(lambda line: line.display_type == 'product'):
            errors += [error['message'] for error in line._l10n_ae_pint_get_errors()]
        # ibr-128-ae / ibr-144-ae: not checked by Odoo's builder.
        for partner in (company_partner, self.commercial_partner_id):
            if partner.country_code == 'AE' and not (partner.street and partner.city and partner.state_id):
                errors.append(_("%(partner)s: set the Street, City and State (Emirate).",
                                partner=partner.display_name))
        if not self.commercial_partner_id.country_id:
            errors.append(_("%(partner)s: set the Country.", partner=self.commercial_partner_id.display_name))
        xml_content, xml_errors = builder.with_context(evatra_submit=True)._export_invoice(self)
        errors += sorted(xml_errors)
        # ibr-150-ae: not checked by Odoo's builder.
        if (company_partner.country_code == 'AE' and company_partner.vat
                and not company_partner.l10n_ae_registration_identifier):
            errors.append(_("%(partner)s: set the Registration Identifier and its type [IBR-150-AE].",
                            partner=company_partner.display_name))
        if errors:
            raise UserError(_("%(move)s cannot be sent to EVATRA:", move=self.display_name)
                            + "\n- " + "\n- ".join(dict.fromkeys(errors)))
        return xml_content, builder._export_invoice_filename(self)

    def action_evatra_submit(self):
        """Submit a posted customer invoice or credit note to EVATRA."""
        self.ensure_one()
        move = self
        # A double click must not send the invoice twice.
        self.lock_for_update()
        if move.country_code != 'AE':
            raise UserError(_("EVATRA E-Invoicing is only available for UAE companies."))
        if move.state != 'posted':
            raise UserError(_("Only posted invoices can be submitted to EVATRA."))
        if move.move_type not in ('out_invoice', 'out_refund'):
            raise UserError(_("Only customer invoices and credit notes can be submitted to EVATRA."))
        if move.evatra_document_ids.filtered(lambda d: d.state in ('pending', 'processing', 'completed')):
            raise UserError(_("%(move)s was already sent to EVATRA.", move=move.display_name))
        if not move.invoice_line_ids.filtered(lambda line: line.display_type == 'product'):
            raise UserError(_("Invoice must have at least one product line."))

        company = move.company_id
        credentials = company.sudo()
        if not credentials.evatra_api_key or not credentials.evatra_email:
            raise UserError(_(
                "EVATRA API Key or User Email is missing for %(company)s. "
                "Please configure credentials in Accounting Settings.",
                company=company.display_name))

        move._evatra_compute_missing()
        xml_content, filename = move._evatra_generate_xml()

        partner = move.commercial_partner_id
        emails = move._evatra_get_receiver_emails()
        payload = {
            "apiKey": credentials.evatra_api_key,
            "invoiceType": "UAE_PINT",
            "invoiceSource": "ERP",
            "businessType": move.evatra_business_type or "B2B",
            "receiverEmails": emails,
            "base64Document": base64.b64encode(xml_content).decode(),
        }
        if company.evatra_company_id:
            payload["compId"] = company.evatra_company_id

        res = company._evatra_get_client().send_document_async(payload)

        tracking_id = res.get('trackingId')
        api_status = (res.get('status') or 'PENDING').lower()
        if api_status not in dict(self.env['evatra.document']._fields['state'].selection):
            api_status = 'pending'

        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'raw': xml_content,
            'mimetype': 'application/xml',
            'res_model': 'account.move',
            'res_id': move.id,
        })
        # The API key and the Base64 copy of the XML are not stored.
        stored = {k: v for k, v in payload.items() if k not in ('apiKey', 'base64Document')}
        vals = {
            'tracking_id': tracking_id,
            'state': api_status,
            'sent_payload': json.dumps(stored, indent=2),
            'response_payload': json.dumps(res, indent=2),
            'sent_xml_attachment_id': attachment.id,
            'company_id': company.id,
            'move_id': move.id,
            'error_type': False,
            'error_message': False,
            'queued': False,
        }
        doc = move.evatra_document_ids.filtered(lambda d: d.state == 'draft')[:1]
        if doc:
            doc.write(vals)
        else:
            self.env['evatra.document'].create(vals)

        move.message_post(body=_(
            "Invoice submitted to EVATRA. Tracking ID: %(trk)s, status: %(st)s",
            trk=tracking_id or _("N/A"), st=api_status,
        ), attachment_ids=[])

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Submitted to EVATRA"),
                'message': _("Invoice submitted. Tracking ID: %(tracking)s", tracking=tracking_id or ""),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_evatra_view_documents(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("EVATRA Documents"),
            'res_model': 'evatra.document',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
        }
