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
from odoo import models


class AccountEdiXmlPintAe(models.AbstractModel):
    """Add the EVATRA invoice values to Odoo's PINT AE XML, only for EVATRA submissions."""
    _inherit = 'account.edi.xml.pint_ae'

    def _ubl_add_buyer_reference_node(self, vals):
        super()._ubl_add_buyer_reference_node(vals)
        invoice = vals.get('invoice')
        if self.env.context.get('evatra_json_submit') and invoice and invoice.l10n_ae_evatra_buyer_reference:
            vals['document_node']['cbc:BuyerReference'] = {'_text': invoice.l10n_ae_evatra_buyer_reference}

    def _ubl_add_billing_reference_nodes(self, vals):
        super()._ubl_add_billing_reference_nodes(vals)
        invoice = vals.get('invoice')
        if (not self.env.context.get('evatra_json_submit') or not invoice or invoice.move_type != 'out_refund'
                or invoice.l10n_ae_credit_note_reason == 'VD'
                or not invoice.l10n_ae_evatra_original_invoice_reference
                or vals['document_node'].get('cac:BillingReference')):
            return
        reference = {'cbc:ID': {'_text': invoice.l10n_ae_evatra_original_invoice_reference}}
        if invoice.l10n_ae_evatra_original_invoice_date:
            reference['cbc:IssueDate'] = {'_text': invoice.l10n_ae_evatra_original_invoice_date}
        vals['document_node']['cac:BillingReference'] = [{'cac:InvoiceDocumentReference': reference}]

    def _ubl_add_accounting_customer_party_endpoint_id_node(self, vals):
        super()._ubl_add_accounting_customer_party_endpoint_id_node(vals)
        invoice = vals.get('invoice')
        if not self.env.context.get('evatra_json_submit') or not invoice:
            return
        partner = invoice.commercial_partner_id
        if (partner.l10n_ae_evatra_is_peppol and partner.l10n_ae_evatra_peppol_id
                and not invoice._l10n_ae_get_predefined_buyer_endpoint()):
            scheme, _sep, value = partner.l10n_ae_evatra_peppol_id.rpartition(':')
            vals['party_node']['cbc:EndpointID'] = {
                '_text': value,
                'schemeID': scheme or partner.l10n_ae_evatra_endpoint_scheme or '0235',
            }
