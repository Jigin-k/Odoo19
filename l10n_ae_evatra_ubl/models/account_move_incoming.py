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
"""Create draft vendor bills / refunds from documents received in EVATRA."""
import json
import logging

from markupsafe import Markup, escape

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

from odoo.addons.l10n_ae_evatra_ubl.lib.evatra_client import EvatraClient

_logger = logging.getLogger(__name__)

CREDIT_NOTE_TYPE_CODES = {'381', '261', '262', '296', '308', '532'}


def _val(node, *path, default=None):
    """Read nested UBL-JSON values, e.g. _val(party, 'PartyName', 0, 'Name', 'Value')."""
    for key in path:
        if node is None:
            return default
        if isinstance(key, int):
            if not isinstance(node, list) or len(node) <= key:
                return default
            node = node[key]
        else:
            if not isinstance(node, dict):
                return default
            node = node.get(key)
    return default if node is None else node


def _num(node, *path, default=0.0):
    value = _val(node, *path)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _strip_endpoint(endpoint):
    """'iso6523-actorid-upis::0235:1004514665' -> '0235:1004514665'."""
    if not endpoint:
        return ''
    return endpoint.split('::')[-1].strip()


class AccountMove(models.Model):
    _inherit = 'account.move'

    # ------------------------------------------------------------------
    # Partner / tax / currency matching
    # ------------------------------------------------------------------

    @api.model
    def _evatra_find_or_create_supplier(self, party, summary, company, warnings):
        Partner = self.env['res.partner']
        company_domain = Partner._check_company_domain(company)
        vat = (_val(party, 'PartyTaxScheme', 0, 'CompanyID', 'Value')
               or summary.get('supplierVat') or '').strip()
        endpoint_scheme = _val(party, 'EndpointID', 'schemeID')
        endpoint_value = _val(party, 'EndpointID', 'Value')
        peppol_id = (f"{endpoint_scheme}:{endpoint_value}" if endpoint_scheme and endpoint_value
                     else _strip_endpoint(summary.get('supplierEndpoint')))
        name = (_val(party, 'PartyLegalEntity', 0, 'RegistrationName', 'Value')
                or _val(party, 'PartyName', 0, 'Name', 'Value')
                or summary.get('supplierName') or _("Unknown supplier"))

        partner = Partner.browse()
        if vat:
            partner = Partner.search([*company_domain, ('vat', '=', vat)], order='is_company desc, id', limit=1)
        if not partner and peppol_id:
            partner = Partner.search([*company_domain, ('evatra_peppol_id', '=', peppol_id)], limit=1)
        if not partner and vat and len(vat) >= 10:
            # Same TIN (first 10 digits of the 15-digit TRN), e.g. another branch.
            partner = Partner.search([*company_domain, ('vat', '=like', vat[:10] + '%')],
                                     order='is_company desc, id', limit=1)
        if partner:
            return partner.commercial_partner_id

        address = party.get('PostalAddress') or {}
        country_code = _val(address, 'Country', 'IdentificationCode', 'Value') or summary.get('supplierCountryCode')
        country = self.env['res.country'].search([('code', '=', (country_code or 'AE').upper())], limit=1)
        vals = {
            'name': name,
            'is_company': True,
            'street': _val(address, 'StreetName', 'Value') or False,
            'street2': _val(address, 'AdditionalStreetName', 'Value') or False,
            'city': _val(address, 'CityName', 'Value') or False,
            'zip': _val(address, 'PostalZone', 'Value') or False,
            'country_id': country.id or False,
            'email': _val(party, 'Contact', 'ElectronicMail', 'Value') or False,
            'phone': _val(party, 'Contact', 'Telephone', 'Value') or False,
            'evatra_is_peppol': bool(peppol_id),
            'evatra_peppol_id': peppol_id or False,
            'evatra_uuid': summary.get('supplierId') or False,
            'company_id': False,
        }
        if vat:
            try:
                with self.env.cr.savepoint():
                    partner = Partner.create({**vals, 'vat': vat})
                warnings.append(_("New supplier %(name)s was created from the e-invoice. Please review it.",
                                  name=partner.display_name))
                return partner
            except ValidationError:
                warnings.append(_("Supplier TRN %(vat)s was rejected by Odoo's VAT check; "
                                  "the supplier was created without it.", vat=vat))
        partner = Partner.create(vals)
        warnings.append(_("New supplier %(name)s was created from the e-invoice. Please review it.",
                          name=partner.display_name))
        return partner

    @api.model
    def _evatra_find_purchase_tax(self, category, percent, company, cache):
        key = (category or 'S', round(percent or 0.0, 2))
        if key in cache:
            return cache[key]
        Tax = self.env['account.tax']
        base_domain = [
            *Tax._check_company_domain(company),
            ('type_tax_use', '=', 'purchase'),
            ('amount_type', '=', 'percent'),
        ]
        taxes = Tax.search(base_domain)
        same_rate = taxes.filtered(lambda t: float_compare(t.amount, key[1], precision_digits=2) == 0)
        tax = same_rate.filtered(lambda t: t.ubl_cii_tax_category_code == key[0])[:1]
        if not tax and key[0] == 'S':
            # Prefer plain domestic VAT over reverse-charge / import taxes.
            tax = (same_rate.filtered(lambda t: not t.tax_group_id or 'reverse' not in (t.name or '').lower())
                   or same_rate)[:1]
        cache[key] = tax
        return tax

    @api.model
    def _evatra_find_product(self, item, partner, company):
        """Match on the supplier's code for this vendor, our own code, or the barcode.

        The supplier's item code is never compared with our internal references:
        equal numbers would pick unrelated products.
        """
        Product = self.env['product.product']
        domain = [*Product._check_company_domain(company)]
        seller_code = _val(item, 'SellersItemIdentification', 'ID', 'Value')
        if seller_code:
            supplierinfo = self.env['product.supplierinfo'].search([
                *self.env['product.supplierinfo']._check_company_domain(company),
                ('partner_id', 'child_of', partner.id),
                ('product_code', '=', seller_code),
            ], limit=1)
            if supplierinfo:
                return supplierinfo.product_id or supplierinfo.product_tmpl_id.product_variant_id
        for field_name, key in (('default_code', 'BuyersItemIdentification'),
                                ('barcode', 'StandardItemIdentification')):
            code = _val(item, key, 'ID', 'Value')
            if code:
                product = Product.search([*domain, (field_name, '=', code)], limit=1)
                if product:
                    return product
        return Product

    # ------------------------------------------------------------------
    # Bill creation
    # ------------------------------------------------------------------

    @api.model
    def _evatra_create_bill_from_incoming(self, client, journal, summary):
        """Create one draft vendor bill/refund from an EVATRA incoming document.

        :param client: EvatraClient
        :param journal: purchase account.journal
        :param summary: one entry of search-documents 'invoiceList'
        :return: account.move
        """
        company = journal.company_id
        evatra_id = summary['id']
        data = client.get_invoice(evatra_id) or {}
        inv = data.get('invoice') or {}
        if not inv:
            raise UserError(_("EVATRA returned no invoice content for document %(id)s.", id=evatra_id))

        warnings = []
        type_code = str(_val(inv, 'InvoiceTypeCode', 'Value') or summary.get('typeCode') or '380')
        move_type = 'in_refund' if type_code in CREDIT_NOTE_TYPE_CODES else 'in_invoice'

        currency_code = _val(inv, 'DocumentCurrencyCode', 'Value') or summary.get('currency') or company.currency_id.name
        currency = self.env['res.currency'].with_context(active_test=False).search([('name', '=', currency_code)], limit=1)
        if not currency:
            raise UserError(_("Currency %(code)s does not exist in Odoo.", code=currency_code))
        if not currency.active:
            currency.active = True
            warnings.append(_("Currency %(code)s was activated for this bill.", code=currency_code))

        supplier_party = _val(inv, 'AccountingSupplierParty', 'Party') or {}
        partner = self._evatra_find_or_create_supplier(supplier_party, summary, company, warnings)

        tax_cache = {}
        line_cmds = []
        for line in inv.get('InvoiceLine') or inv.get('CreditNoteLine') or []:
            qty = _num(line, 'InvoicedQuantity', 'Value', default=0.0) or _num(line, 'CreditedQuantity', 'Value', default=0.0)
            line_total = _num(line, 'LineExtensionAmount', 'Value')
            base_qty = _num(line, 'Price', 'BaseQuantity', 'Value', default=1.0) or 1.0
            price_unit = _num(line, 'Price', 'PriceAmount', 'Value') / base_qty
            if not qty:
                qty = 1.0
                price_unit = line_total
            discount = 0.0
            gross = price_unit * qty
            if not float_is_zero(gross, precision_digits=2) and float_compare(gross, line_total, precision_digits=2) != 0:
                if abs(line_total) < abs(gross):
                    discount = (1 - line_total / gross) * 100.0
                else:
                    price_unit = line_total / qty

            item = line.get('Item') or {}
            name = _val(item, 'Name', 'Value') or _val(item, 'Description', 0, 'Value') or _("Line %s", _val(line, 'ID', 'Value'))
            description = _val(item, 'Description', 0, 'Value')
            if description and description != name:
                name = f"{name}\n{description}"

            category = _val(item, 'ClassifiedTaxCategory', 0, 'ID', 'Value') or 'S'
            percent = _num(item, 'ClassifiedTaxCategory', 0, 'Percent', 'Value')
            tax = self._evatra_find_purchase_tax(category, percent, company, tax_cache)
            if not tax and category != 'O':
                warnings.append(_("No purchase tax found for VAT category %(cat)s at %(pct)s%% (line: %(line)s).",
                                  cat=category, pct=percent, line=name.split('\n')[0]))

            product = self._evatra_find_product(item, partner, company)

            vals = {
                'name': name,
                'quantity': qty,
                'price_unit': price_unit,
                'discount': discount,
                'tax_ids': [Command.set(tax.ids)],
            }
            if product:
                vals['product_id'] = product.id
            line_cmds.append(Command.create(vals))

        # Document-level allowances (discounts) and charges
        for ac in inv.get('AllowanceCharge') or []:
            amount = _num(ac, 'Amount', 'Value')
            if float_is_zero(amount, precision_digits=2):
                continue
            is_charge = str(_val(ac, 'ChargeIndicator', 'Value', default=_val(ac, 'ChargeIndicator'))).lower() == 'true'
            category = _val(ac, 'TaxCategory', 0, 'ID', 'Value') or _val(ac, 'TaxCategory', 'ID', 'Value') or 'S'
            percent = _num(ac, 'TaxCategory', 0, 'Percent', 'Value') or _num(ac, 'TaxCategory', 'Percent', 'Value')
            tax = self._evatra_find_purchase_tax(category, percent, company, tax_cache)
            reason = _val(ac, 'AllowanceChargeReason', 0, 'Value') or _val(ac, 'AllowanceChargeReason', 'Value')
            line_cmds.append(Command.create({
                'name': reason or (_("Charge") if is_charge else _("Discount")),
                'quantity': 1.0,
                'price_unit': amount if is_charge else -amount,
                'tax_ids': [Command.set(tax.ids)],
            }))

        if not line_cmds:
            raise UserError(_("The received document has no invoice lines."))

        invoice_number = _val(inv, 'ID', 'Value') or summary.get('invoiceNumber')
        issue_date = _val(inv, 'IssueDate', 'Value') or summary.get('issueDate')
        due_date = _val(inv, 'DueDate', 'Value') or summary.get('dueDate')
        notes = [n.get('Value') for n in (inv.get('Note') or []) if isinstance(n, dict) and n.get('Value')]

        move_vals = {
            'move_type': move_type,
            'journal_id': journal.id,
            'company_id': company.id,
            'partner_id': partner.id,
            'currency_id': currency.id,
            'ref': invoice_number,
            'invoice_date': fields.Date.to_date(issue_date) if issue_date else False,
            'invoice_line_ids': line_cmds,
            'narration': '\n'.join(notes) or False,
        }
        if due_date:
            move_vals['invoice_date_due'] = fields.Date.to_date(due_date)
        if move_type == 'in_refund':
            billing_ref = _val(inv, 'BillingReference', 0, 'InvoiceDocumentReference', 'ID', 'Value')
            if billing_ref:
                move_vals['ref'] = f"{invoice_number} ({billing_ref})"

        move = self.with_company(company).create(move_vals)
        if due_date and move.invoice_date_due != fields.Date.to_date(due_date):
            move.invoice_date_due = fields.Date.to_date(due_date)

        # Check totals against the supplier's document
        expected_total = _num(inv, 'LegalMonetaryTotal', 'TaxInclusiveAmount', 'Value',
                              default=summary.get('taxInclusiveAmount') or 0.0)
        expected_tax = _num(inv, 'TaxTotal', 0, 'TaxAmount', 'Value', default=0.0)
        if expected_total and currency.compare_amounts(move.amount_total, expected_total) != 0:
            warnings.append(_("Total differs from the supplier's e-invoice: Odoo %(odoo)s vs e-invoice %(einv)s %(cur)s.",
                              odoo=move.amount_total, einv=expected_total, cur=currency.name))
        elif expected_tax and currency.compare_amounts(move.amount_tax, expected_tax) != 0:
            warnings.append(_("VAT differs from the supplier's e-invoice: Odoo %(odoo)s vs e-invoice %(einv)s %(cur)s.",
                              odoo=move.amount_tax, einv=expected_tax, cur=currency.name))

        if invoice_number and self.search_count([
            ('id', '!=', move.id),
            ('company_id', '=', company.id),
            ('move_type', '=', move_type),
            ('commercial_partner_id', '=', partner.commercial_partner_id.id),
            ('ref', '=', invoice_number),
            ('state', '!=', 'cancel'),
        ], limit=1):
            warnings.append(_("Possible duplicate: a bill with reference %(ref)s already exists "
                              "for this supplier.", ref=invoice_number))

        # Original files (XML / PDF) as attachments
        attachments = self.env['ir.attachment']
        try:
            files = EvatraClient.extract_documents(client.get_document(evatra_id, "XML-PDF"))
        except Exception as exc:
            files = {}
            warnings.append(_("Could not download the original XML/PDF: %(error)s", error=str(exc)))
        safe_name = (invoice_number or evatra_id).replace('/', '_')
        pdf_b64 = files.get('PDF') or files.get('GPDF')
        if pdf_b64:
            attachments |= self.env['ir.attachment'].create({
                'name': f"{safe_name}.pdf", 'datas': pdf_b64, 'mimetype': 'application/pdf',
                'res_model': 'account.move', 'res_id': move.id,
            })
        if files.get('XML'):
            attachments |= self.env['ir.attachment'].create({
                'name': f"{safe_name}.xml", 'datas': files['XML'], 'mimetype': 'application/xml',
                'res_model': 'account.move', 'res_id': move.id,
            })
        if attachments and 'message_main_attachment_id' in move._fields:
            move.message_main_attachment_id = attachments[:1]

        self.env['evatra.document'].create({
            'direction': 'incoming',
            'evatra_invoice_id': evatra_id,
            'document_uuid': evatra_id,
            'company_id': company.id,
            'move_id': move.id,
            'state': 'completed',
            'sending_result': summary.get('status'),
            'response_payload': json.dumps(data, indent=2, default=str),
            'pdf_attachment_id': attachments.filtered(lambda a: a.mimetype == 'application/pdf')[:1].id,
            'xml_attachment_id': attachments.filtered(lambda a: a.mimetype == 'application/xml')[:1].id,
        })

        body = Markup("%s<br/>%s") % (
            _("Received from EVATRA (Peppol)."),
            _("Supplier invoice %(number)s, EVATRA ID %(id)s", number=invoice_number or '-', id=evatra_id),
        )
        if warnings:
            body += Markup("<br/><b>%s</b><ul>%s</ul>") % (
                _("Please check:"),
                Markup('').join(Markup("<li>%s</li>") % escape(w) for w in warnings),
            )
        move.message_post(body=body, attachment_ids=attachments.ids)
        return move
