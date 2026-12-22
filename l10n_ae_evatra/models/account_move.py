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
import json
import logging
import uuid
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import sql
from odoo.addons.l10n_ae_evatra.lib.ubl_dto import xml_to_ubl_dto

_logger = logging.getLogger(__name__)

INVOICE_TYPE_CODE_SELECTION = [
    ('380', "380 - Commercial Invoice"),
    ('381', "381 - Credit Note"),
    ('386', "386 - Prepayment Invoice"),
    ('388', "388 - Tax Invoice"),
]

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
# existing invoices are filled only when they are submitted.
EVATRA_MOVE_COLUMNS = [
    ('l10n_ae_evatra_invoice_type_code', 'varchar'),
    ('l10n_ae_evatra_business_type', 'varchar'),
    ('l10n_ae_evatra_buyer_reference', 'varchar'),
    ('l10n_ae_evatra_original_invoice_reference', 'varchar'),
    ('l10n_ae_evatra_original_invoice_date', 'date'),
]

class AccountMove(models.Model):
    """Extend account.move to generate UBL 2.1 payloads and submit invoices/credit notes to EVATRA."""
    _inherit = 'account.move'

    l10n_ae_evatra_document_ids = fields.One2many(
        comodel_name='l10n.ae.evatra.document', inverse_name='move_id', string="EVATRA Documents")
    l10n_ae_evatra_document_count = fields.Integer(compute='_compute_l10n_ae_evatra_document_count')
    l10n_ae_evatra_state = fields.Selection(
        related='l10n_ae_evatra_document_ids.state', string="EVATRA Status")
    l10n_ae_evatra_tracking_id = fields.Char(
        related='l10n_ae_evatra_document_ids.tracking_id', string="EVATRA Tracking ID")

    l10n_ae_evatra_invoice_type_code = fields.Selection(
        selection=INVOICE_TYPE_CODE_SELECTION, string="Evatra Invoice Type Code",
        compute='_compute_l10n_ae_evatra_invoice_type_code', store=True, readonly=False, copy=False,
        help="Sent as 'InvoiceTypeCode' in UBL JSON payload.",
    )
    l10n_ae_evatra_business_type = fields.Selection(
        selection=[('B2B', "B2B"), ('B2C', "B2C"), ('B2G', "B2G")],
        string="Evatra Business Type",
        compute='_compute_l10n_ae_evatra_business_type', store=True, readonly=False, copy=False,
        help="Business type category for EVATRA submission.",
    )
    l10n_ae_evatra_buyer_reference = fields.Char(
        string="Evatra Buyer Reference", compute='_compute_l10n_ae_evatra_buyer_reference',
        store=True, readonly=False, copy=False,
        help="Purchase order or buyer reference identifier.",
    )
    l10n_ae_evatra_payment_means_code = fields.Selection(
        selection=PAYMENT_MEANS_CODE_SELECTION, string="Evatra Payment Means Code",
        copy=False,
        help="Leave empty to let Odoo decide from the payment method and the recipient bank.",
    )
    l10n_ae_evatra_original_invoice_reference = fields.Char(
        string="Evatra Original Invoice Reference",
        compute='_compute_l10n_ae_evatra_original_invoice_reference', store=True, readonly=False, copy=False,
        help="Original invoice reference for credit notes.",
    )
    l10n_ae_evatra_original_invoice_date = fields.Date(
        string="Evatra Original Invoice Date",
        compute='_compute_l10n_ae_evatra_original_invoice_date', store=True, readonly=False, copy=False,
        help="Original invoice issue date for credit notes.",
    )

    def _auto_init(self):
        """Create the stored computed columns empty so installation does not recompute every move."""
        for column, column_type in EVATRA_MOVE_COLUMNS:
            if not sql.column_exists(self.env.cr, 'account_move', column):
                sql.create_column(self.env.cr, 'account_move', column, column_type)
        return super()._auto_init()

    def _l10n_ae_evatra_compute_missing(self):
        """Run all EVATRA computes on the given moves (used before submission)."""
        self._compute_l10n_ae_evatra_invoice_type_code()
        self._compute_l10n_ae_evatra_business_type()
        self._compute_l10n_ae_evatra_buyer_reference()
        self._compute_l10n_ae_evatra_original_invoice_reference()
        self._compute_l10n_ae_evatra_original_invoice_date()

    @api.depends('l10n_ae_evatra_document_ids')
    def _compute_l10n_ae_evatra_document_count(self):
        """Compute the total count of related EVATRA submission documents."""
        for move in self:
            move.l10n_ae_evatra_document_count = len(move.l10n_ae_evatra_document_ids)

    @api.depends('move_type')
    def _compute_l10n_ae_evatra_invoice_type_code(self):
        """Set default Peppol Invoice Type Code ('381' for credit notes, '380' for invoices)."""
        for move in self:
            if move.move_type == 'out_refund':
                move.l10n_ae_evatra_invoice_type_code = '381'
            else:
                move.l10n_ae_evatra_invoice_type_code = move.l10n_ae_evatra_invoice_type_code or '380'

    @api.depends('partner_id')
    def _compute_l10n_ae_evatra_business_type(self):
        """Determine EVATRA business classification (B2C for individuals, company default for B2B)."""
        for move in self:
            if not move.partner_id.commercial_partner_id.is_company:
                move.l10n_ae_evatra_business_type = 'B2C'
            else:
                move.l10n_ae_evatra_business_type = move.company_id.l10n_ae_evatra_business_type or 'B2B'

    @api.depends('ref', 'name')
    def _compute_l10n_ae_evatra_buyer_reference(self):
        """Default the buyer reference from the invoice reference or invoice name."""
        for move in self:
            if not move.l10n_ae_evatra_buyer_reference:
                move.l10n_ae_evatra_buyer_reference = move.ref or move.name or ""

    @api.depends('reversed_entry_id')
    def _compute_l10n_ae_evatra_original_invoice_reference(self):
        """Extract the original invoice name for credit notes."""
        for move in self:
            if move.reversed_entry_id and not move.l10n_ae_evatra_original_invoice_reference:
                move.l10n_ae_evatra_original_invoice_reference = move.reversed_entry_id.name

    @api.depends('reversed_entry_id')
    def _compute_l10n_ae_evatra_original_invoice_date(self):
        """Extract the original invoice issue date for credit notes."""
        for move in self:
            if move.reversed_entry_id and not move.l10n_ae_evatra_original_invoice_date:
                move.l10n_ae_evatra_original_invoice_date = move.reversed_entry_id.invoice_date

    def action_l10n_ae_evatra_view_documents(self):
        """Open linked EVATRA documents."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("EVATRA Documents"),
            'res_model': 'l10n.ae.evatra.document',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
        }

    # ------------------------------------------------------------------
    # Hooks into Odoo's PINT AE builder
    # ------------------------------------------------------------------

    def l10n_ae_get_payment_means_details(self):
        self.ensure_one()
        code = self.l10n_ae_evatra_payment_means_code
        if code:
            name = dict(PAYMENT_MEANS_CODE_SELECTION)[code].split(' - ', 1)[1]
            return int(code), name
        return super().l10n_ae_get_payment_means_details()

    def _l10n_ae_get_predefined_buyer_endpoint(self):
        endpoint = super()._l10n_ae_get_predefined_buyer_endpoint()
        # Peppol status is managed through EVATRA here, not verified by Odoo.
        # Deemed Supply (9900000097) applies whoever the buyer is.
        if endpoint != '9900000097' and self.commercial_partner_id.l10n_ae_evatra_is_peppol:
            return False
        return endpoint

    # ------------------------------------------------------------------
    # Submission
    # ------------------------------------------------------------------

    def action_l10n_ae_evatra_submit(self):
        """Submit posted customer invoices / credit notes to EVATRA."""
        tracking_id = False
        for move in self:
            if move.country_code != 'AE':
                raise UserError(_("EVATRA E-Invoicing is only available for UAE companies."))
            if move.state != 'posted':
                raise UserError(_("Only posted invoices can be submitted to EVATRA."))
            if move.move_type not in ('out_invoice', 'out_refund'):
                raise UserError(_("Only customer invoices and credit notes can be submitted to EVATRA."))
            if move.l10n_ae_evatra_document_ids.filtered(
                    lambda d: d.state in ('pending', 'processing', 'completed')):
                raise UserError(_("%(move)s was already sent to EVATRA.", move=move.display_name))
            if not move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
                raise UserError(_("Invoice must have at least one product line."))

            company = move.company_id
            credentials = company.sudo()
            if not credentials.l10n_ae_evatra_api_key or not credentials.l10n_ae_evatra_email:
                raise UserError(_(
                    "EVATRA API Key or User Email is missing for %(company)s. "
                    "Please configure credentials in Accounting Settings.",
                    company=company.display_name))
            if not credentials.l10n_ae_evatra_company_id:
                raise UserError(_(
                    "Set the Evatra Company UUID for %(company)s. The JSON submission requires it.",
                    company=company.display_name))

            move._l10n_ae_evatra_compute_missing()
            payload = move._l10n_ae_evatra_build_payload()
            res = company._l10n_ae_evatra_get_client().send_document_async_json(payload)

            tracking_id = res.get('trackingId')
            api_status = (res.get('status') or 'PENDING').lower()
            if api_status not in dict(self.env['l10n.ae.evatra.document']._fields['state'].selection):
                api_status = 'pending'

            # The API key is not stored.
            stored = {k: v for k, v in payload.items() if k != 'apiKey'}
            vals = {
                'tracking_id': tracking_id,
                'state': api_status,
                'sent_payload': json.dumps(stored, indent=2),
                'response_payload': json.dumps(res, indent=2),
                'company_id': company.id,
                'move_id': move.id,
                'error_type': False,
                'error_message': False,
            }
            doc = move.l10n_ae_evatra_document_ids.filtered(lambda d: d.state == 'draft')[:1]
            if doc:
                doc.write(vals)
            else:
                self.env['l10n.ae.evatra.document'].create(vals)

            move.message_post(body=_(
                "Invoice submitted to EVATRA. Tracking ID: %(trk)s, status: %(st)s",
                trk=tracking_id or _("N/A"), st=api_status,
            ))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Submitted to EVATRA"),
                'message': _("Invoice submitted. Tracking ID: %(tracking)s", tracking=tracking_id or ""),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            }
        }

    def _l10n_ae_evatra_generate_xml(self):
        """Return the PINT AE XML of the invoice, or raise listing what is missing."""
        self.ensure_one()
        builder = self.env['account.edi.xml.pint_ae']
        company_partner = self.company_id.partner_id.commercial_partner_id
        errors = []
        for record in (self, company_partner, self.commercial_partner_id):
            errors += [error['message'] for error in record._l10n_ae_pint_get_errors()]
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            errors += [error['message'] for error in line._l10n_ae_pint_get_errors()]
        # ibr-128-ae / ibr-144-ae: not checked by Odoo's builder.
        for partner in (company_partner, self.commercial_partner_id):
            if partner.country_code == 'AE' and not (partner.street and partner.city and partner.state_id):
                errors.append(_("%(partner)s: set the Street, City and State (Emirate).",
                                partner=partner.display_name))
        xml_content, xml_errors = builder.with_context(evatra_json_submit=True)._export_invoice(self)
        errors += sorted(xml_errors)
        if errors:
            raise UserError(_("%(move)s cannot be sent to EVATRA:", move=self.display_name)
                            + "\n- " + "\n- ".join(dict.fromkeys(errors)))
        return xml_content

    def _l10n_ae_evatra_build_payload(self):
        """Request body of /invoice/send-document-async-json."""
        self.ensure_one()
        company = self.company_id.sudo()
        partner = self.commercial_partner_id

        ubl_dto, skipped = xml_to_ubl_dto(self._l10n_ae_evatra_generate_xml())
        if skipped:
            _logger.warning("EVATRA: not representable in ublDto for %s: %s", self.name, skipped)
        ubl_dto.update({
            "Type": "UAE_PINT",
            "Format": "EASY_INVOICE",
            "ProfileType": "EN16931",
            "InvoiceSource": "ERP",
            "CompanyId": company.l10n_ae_evatra_company_id,
            "IsPeppolParticipant": partner.l10n_ae_evatra_is_peppol,
        })
        if partner.l10n_ae_evatra_uuid:
            ubl_dto["PartnerUuid"] = partner.l10n_ae_evatra_uuid
        # EVATRA's JSON to XML conversion rejects PaymentID (optional) placed in PaymentMeans:
        # "The element 'PaymentID' is not expected at this position".
        for means in ubl_dto.get("PaymentMeans", []):
            means.pop("PaymentID", None)
            means.get("PaymentMeansCode", {}).pop("name", None)
        ubl_dto.setdefault("UUID", {"Value": str(uuid.uuid4())})
        ubl_dto.setdefault("DueDate", {"Value": (self.invoice_date_due or self.invoice_date).isoformat()})

        email = self.partner_id.email or partner.email or company.email
        return {
            "apiKey": company.l10n_ae_evatra_api_key,
            "compId": company.l10n_ae_evatra_company_id,
            "businessType": self.l10n_ae_evatra_business_type or "B2B",
            "receiverEmails": [email] if email else [],
            "ublDto": ubl_dto,
        }
