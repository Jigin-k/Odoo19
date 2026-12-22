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

    def _init_invoice_export_values(self, invoice):
        """Send a discount line, such as a loyalty reward, as a document level discount.

        PINT AE refuses an item with a negative net price (IBR-027), so a line that takes an amount
        off the invoice cannot go out as a line. Odoo's builder already knows how to send a global
        discount as a document level allowance, with its own tax category, so such lines are flagged
        for it. Nothing changes on the invoice itself.
        """
        vals = super()._init_invoice_export_values(invoice)
        if self.env.context.get('evatra_submit') and self._is_document(vals, 'invoice', 'credit_note'):
            for base_line in vals['base_lines']:
                net_price = base_line['price_unit'] * base_line['quantity'] * (1 - base_line['discount'] / 100)
                if not base_line['special_type'] and net_price < 0:
                    base_line['special_type'] = 'global_discount'
        return vals

    def _ubl_should_export_global_discount_as_line(self, vals):
        if self.env.context.get('evatra_submit'):
            return False
        return super()._ubl_should_export_global_discount_as_line(vals)

    def _ubl_add_buyer_reference_node(self, vals):
        super()._ubl_add_buyer_reference_node(vals)
        invoice = vals.get('invoice')
        if self.env.context.get('evatra_submit') and invoice and invoice.evatra_buyer_reference:
            vals['document_node']['cbc:BuyerReference'] = {'_text': invoice.evatra_buyer_reference}

    def _ubl_add_billing_reference_nodes(self, vals):
        super()._ubl_add_billing_reference_nodes(vals)
        invoice = vals.get('invoice')
        if (not self.env.context.get('evatra_submit') or not invoice or invoice.move_type != 'out_refund'
                or invoice.l10n_ae_credit_note_reason == 'VD'
                or not invoice.evatra_original_invoice_reference
                or vals['document_node'].get('cac:BillingReference')):
            return
        reference = {'cbc:ID': {'_text': invoice.evatra_original_invoice_reference}}
        if invoice.evatra_original_invoice_date:
            reference['cbc:IssueDate'] = {'_text': invoice.evatra_original_invoice_date}
        vals['document_node']['cac:BillingReference'] = [{'cac:InvoiceDocumentReference': reference}]

    def _ubl_add_accounting_customer_party_endpoint_id_node(self, vals):
        super()._ubl_add_accounting_customer_party_endpoint_id_node(vals)
        invoice = vals.get('invoice')
        if not self.env.context.get('evatra_submit') or not invoice:
            return
        partner = invoice.commercial_partner_id
        if (partner.evatra_is_peppol and partner.evatra_peppol_id
                and not invoice._l10n_ae_get_predefined_buyer_endpoint()):
            scheme, _sep, value = partner.evatra_peppol_id.rpartition(':')
            vals['party_node']['cbc:EndpointID'] = {
                '_text': value,
                'schemeID': scheme or partner.evatra_endpoint_scheme or '0235',
            }
