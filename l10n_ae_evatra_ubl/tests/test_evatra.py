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
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.l10n_ae_evatra_ubl.lib.evatra_client import EvatraClient


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestEvatra(AccountTestInvoicingCommon):
    """The EVATRA API is always mocked: these tests never use the network."""

    @classmethod
    @AccountTestInvoicingCommon.setup_country('ae')
    def setUpClass(cls):
        super().setUpClass()
        address = {
            'street': "Road 1", 'city': "Dubai", 'state_id': cls.env.ref('base.state_ae_du').id,
            'country_id': cls.env.ref('base.ae').id,
            'l10n_ae_registration_identifier': "123456",
            'l10n_ae_registration_identifier_type': 'TL',
            'l10n_ae_authority_name': "Dubai DED",
        }
        cls.company = cls.company_data['company']
        cls.company.partner_id.write({**address, 'vat': '100400014500003', 'email': "co@example.com"})
        cls.company.write({'evatra_api_key': "key", 'evatra_email': "user@example.com"})
        cls.partner_a.write({**address, 'is_company': True, 'vat': '100500014500003',
                             'email': "buyer@example.com"})
        cls.product_a.l10n_ae_hs_code = '22011000'
        bank = cls.env['res.partner.bank'].create({
            'acc_number': 'AE070331234567890123456', 'partner_id': cls.company.partner_id.id,
        })
        bank.with_context(install_mode=True).allow_out_payment = True
        cls.bank = bank

    def _invoice(self, lines=3):
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_a.id,
            'invoice_date': fields.Date.today(),
            'partner_bank_id': self.bank.id,
            'invoice_line_ids': [Command.create({
                'product_id': self.product_a.id, 'quantity': 2, 'price_unit': 50,
            }) for _index in range(lines)],
        })
        move.action_post()
        return move

    def _submit(self, move):
        with patch.object(EvatraClient, 'send_document_async',
                          return_value={'trackingId': 'T-1', 'status': 'PENDING'}) as send:
            move.action_evatra_submit()
        return send.call_args.args[0]

    def test_submit_xml(self):
        move = self._invoice()
        payload = self._submit(move)
        xml = base64.b64decode(payload['base64Document']).decode()
        self.assertIn('urn:peppol:pint:billing-1@ae-1', xml)
        self.assertIn('Dubai DED', xml)
        self.assertNotIn('compId', payload)
        self.assertEqual(move.evatra_state, 'pending')
        self.assertNotIn('apiKey', move.evatra_document_ids.sent_payload)
        with self.assertRaises(UserError):
            self._submit(move)

    def test_missing_data_is_not_sent(self):
        self.company.partner_id.l10n_ae_registration_identifier = False
        move = self._invoice()
        with self.assertRaisesRegex(UserError, 'IBR-150-AE'), \
                patch.object(EvatraClient, 'send_document_async') as send:
            move.action_evatra_submit()
        send.assert_not_called()

    def test_failed_status(self):
        move = self._invoice(lines=1)
        self._submit(move)
        document = move.evatra_document_ids
        with patch.object(EvatraClient, 'get_document_status',
                          return_value={'status': 'FAILED', 'readableErrors': ['First', 'Second']}):
            document.action_check_status()
        self.assertEqual(document.state, 'failed')
        self.assertEqual(document.error_message, 'First\nSecond')

    def test_environment_sets_url(self):
        self.company.evatra_environment = 'production'
        self.assertEqual(self.company.evatra_base_url, 'https://api.evatrauae.com')
        self.company.evatra_environment = 'stage'
        self.assertEqual(self.company.evatra_base_url, 'https://api-stage.evatrauae.com')

    def test_import_bill(self):
        self.company.evatra_company_id = 'company-uuid'
        unrelated = self.env['product.product'].create({'name': "Unrelated", 'default_code': '6011'})
        matched = self.env['product.product'].create({'name': "Matched", 'barcode': '081753833916'})
        line = {
            'InvoicedQuantity': {'Value': 2}, 'LineExtensionAmount': {'Value': 100},
            'Price': {'PriceAmount': {'Value': 50}},
            'Item': {'Name': {'Value': "Bottle"},
                     'SellersItemIdentification': {'ID': {'Value': '6011'}},
                     'StandardItemIdentification': {'ID': {'Value': '081753833916'}},
                     'ClassifiedTaxCategory': [{'ID': {'Value': 'S'}, 'Percent': {'Value': 5}}]},
        }
        document = {'invoice': {
            'ID': {'Value': 'SUP-1'}, 'DocumentCurrencyCode': {'Value': 'AED'},
            'IssueDate': {'Value': '2026-12-01'},
            'AccountingSupplierParty': {'Party': {'PartyName': [{'Name': {'Value': "Vendor"}}]}},
            'InvoiceLine': [line],
        }}
        listing = {'totalCount': 1, 'invoiceList': [{'id': 'IN-1', 'status': 'RECEIVED'}]}
        with patch.object(EvatraClient, 'search_documents', return_value=listing) as search, \
                patch.object(EvatraClient, 'get_invoice', return_value=document), \
                patch.object(EvatraClient, 'get_document', return_value={}):
            self.assertEqual(self.company._evatra_import_incoming()['created'], 1)
            self.assertEqual(search.call_args_list[0].args[0]['page'], 0)
            bill = self.env['evatra.document'].search([('evatra_invoice_id', '=', 'IN-1')]).move_id
            self.assertEqual(bill.invoice_line_ids.product_id, matched)
            self.assertNotEqual(bill.invoice_line_ids.product_id, unrelated)
            # Deleting the draft bill must be possible, and must not import it again.
            bill.unlink()
            self.assertEqual(self.company._evatra_import_incoming()['created'], 0)

    def test_customer_data_check(self):
        """Customers lacking address details are flagged, found by the filter, and block the submission."""
        partner = self.env['res.partner'].create({
            'name': "Incomplete Buyer", 'is_company': True, 'customer_rank': 1,
            'country_id': self.env.ref('base.ae').id,
        })
        self.assertEqual(partner.evatra_data_status, 'incomplete')
        for label in ("Street", "City", "State (Emirate)", "Tax ID (TRN)"):
            self.assertIn(label, partner.evatra_missing_info)
        Partner = self.env['res.partner']
        self.assertIn(partner, Partner.search([('evatra_data_status', '=', 'incomplete')]))
        self.assertNotIn(partner, Partner.search([('evatra_data_status', '=', 'ok')]))
        self.assertEqual(self.partner_a.evatra_data_status, 'ok')
        self.assertIn(self.partner_a, Partner.search([('evatra_data_status', '=', 'ok')]))
        partner.write({'street': "Road 2", 'city': "Dubai", 'vat': '100500014500004',
                       'state_id': self.env.ref('base.state_ae_du').id})
        self.assertEqual(partner.evatra_data_status, 'ok')
        self.assertFalse(partner.evatra_missing_info)
        person = self.env['res.partner'].create({'name': "A Person", 'customer_rank': 1})
        self.assertEqual(person.evatra_data_status, 'ok')  # B2C: not checked
        self.assertNotIn(person, Partner.search([('evatra_data_status', '=', 'incomplete')]))
        no_country = self.env['res.partner'].create({'name': "No Country", 'is_company': True, 'customer_rank': 1})
        self.assertIn("Country", no_country.evatra_missing_info)
        self.assertIn(no_country, Partner.search([('evatra_data_status', '=', 'incomplete')]))

    def test_receiver_emails_are_cleaned(self):
        """Several addresses or "Name <address>" in the email field must reach EVATRA as plain addresses."""
        self.partner_a.email = '"Buyer, Ltd" <buyer@example.com>, other@example.com; bad address'
        move = self._invoice(lines=1)
        self.assertEqual(move._evatra_get_receiver_emails(), ['buyer@example.com', 'other@example.com'])
        self.partner_a.email = "not an email"
        self.assertEqual(move._evatra_get_receiver_emails(), ['co@example.com'])

    def test_credit_note_xml_type_and_amounts(self):
        """A credit note is its own UBL document type; its amounts stay positive, like an invoice's."""
        from lxml import etree
        invoice = self._invoice(lines=1)
        invoice_root = etree.fromstring(invoice._evatra_generate_xml()[0])
        reversal = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=invoice.ids,
        ).create({'journal_id': invoice.journal_id.id, 'reason': "Returned"})
        credit_note = self.env['account.move'].browse(reversal.refund_moves()['res_id'])
        credit_note.l10n_ae_credit_note_reason = 'DL8.61.1.D'
        credit_note.action_post()
        credit_root = etree.fromstring(credit_note._evatra_generate_xml()[0])
        ns = {'cbc': 'urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2'}
        self.assertTrue(etree.QName(invoice_root).localname == 'Invoice')
        self.assertTrue(etree.QName(credit_root).localname == 'CreditNote')
        type_code = credit_root.findtext('cbc:CreditNoteTypeCode', namespaces=ns)
        invoice_code = invoice_root.findtext('cbc:InvoiceTypeCode', namespaces=ns)
        amounts = {}
        for name, root in (('invoice', invoice_root), ('credit', credit_root)):
            amounts[name] = root.xpath('//*[local-name()="LegalMonetaryTotal"]/*[local-name()="PayableAmount"]/text()')
        self.assertEqual((invoice_code, type_code), ('380', '381'))
        self.assertEqual(amounts['invoice'], amounts['credit'])

    def _run_queue(self):
        """Run the scheduled action; a test cannot commit, so the progress commit is skipped."""
        with patch.object(type(self.env['ir.cron']), '_commit_progress', return_value=float('inf')):
            self.env['evatra.document']._cron_submit_queued()

    def _credit_note(self, invoice, reason=None):
        reversal = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=invoice.ids,
        ).create({'journal_id': invoice.journal_id.id, 'reason': "Returned"})
        credit_note = self.env['account.move'].browse(reversal.refund_moves()['res_id'])
        if reason:
            credit_note.l10n_ae_credit_note_reason = reason
        credit_note.action_post()
        return credit_note

    def test_auto_submit_on_posting(self):
        """With automatic submission on, posting only queues; the scheduled action sends invoice and credit note."""
        self.company.evatra_auto_submit = True
        with patch.object(EvatraClient, 'send_document_async') as send:
            invoice = self._invoice(lines=1)
            send.assert_not_called()  # posting never waits for EVATRA
            self.assertTrue(invoice.evatra_document_ids.queued)
            credit_note = self._credit_note(invoice, reason='DL8.61.1.D')
            self.assertTrue(credit_note.evatra_document_ids.queued)
            send.return_value = {'trackingId': 'T-AUTO', 'status': 'PENDING'}
            self._run_queue()
        self.assertEqual(send.call_count, 2)
        for move in (invoice, credit_note):
            self.assertEqual(move.evatra_state, 'pending')
            self.assertFalse(move.evatra_document_ids.queued)
        self.assertEqual(len(invoice.evatra_document_ids), 1)

    def test_auto_submit_failure_is_recorded(self):
        """A credit note without a reason fails with a message on the document; the posting is kept."""
        self.company.evatra_auto_submit = True
        with patch.object(EvatraClient, 'send_document_async',
                          return_value={'trackingId': 'T-AUTO', 'status': 'PENDING'}) as send:
            invoice = self._invoice(lines=1)
            credit_note = self._credit_note(invoice)  # no reason: IBR-158-AE
            self._run_queue()
        self.assertEqual(credit_note.state, 'posted')
        document = credit_note.evatra_document_ids
        self.assertEqual(document.state, 'failed')
        self.assertFalse(document.queued)
        self.assertIn('IBR-158-AE', document.error_message)
        self.assertEqual(invoice.evatra_state, 'pending')
        self.assertEqual(send.call_count, 1)

    def test_auto_submit_skips_individuals_and_draft_resets(self):
        self.company.evatra_auto_submit = True
        invoice = self._invoice(lines=1)
        invoice.button_draft()
        self._run_queue()
        self.assertFalse(invoice.evatra_document_ids)  # reset to draft before it was sent
        self.partner_a.is_company = False
        invoice.action_post()
        self.assertFalse(invoice.evatra_document_ids)  # B2C is not queued

    def test_discount_line_is_sent_as_document_allowance(self):
        """A negative line (e.g. a loyalty reward) must not go out as a line (IBR-027) but as a discount."""
        from lxml import etree
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_a.id,
            'invoice_date': fields.Date.today(),
            'partner_bank_id': self.bank.id,
            'invoice_line_ids': [
                Command.create({'product_id': self.product_a.id, 'quantity': 2, 'price_unit': 50}),
                Command.create({'product_id': self.product_a.id, 'quantity': 1, 'price_unit': 30}),
                Command.create({'product_id': self.product_a.id, 'quantity': 1, 'price_unit': -20,
                                'name': "10% off your order"}),
            ],
        })
        move.action_post()
        root = etree.fromstring(move._evatra_generate_xml()[0])
        xpath = lambda path: root.xpath(path)  # noqa: E731
        self.assertEqual(len(xpath('//*[local-name()="InvoiceLine"]')), 2)
        self.assertEqual(xpath('//*[local-name()="InvoiceLine"]//*[local-name()="Price"]/*[local-name()="PriceAmount"][number(.) < 0]'), [])
        allowances = xpath('/*/*[local-name()="AllowanceCharge"]')
        self.assertEqual(len(allowances), 1)
        self.assertEqual(allowances[0].xpath('string(*[local-name()="ChargeIndicator"])'), 'false')
        self.assertEqual(float(allowances[0].xpath('string(*[local-name()="Amount"])')), 20.0)
        payable = float(xpath('string(//*[local-name()="LegalMonetaryTotal"]/*[local-name()="PayableAmount"])'))
        self.assertAlmostEqual(payable, move.amount_total, places=2)
        tax = float(xpath('string(/*/*[local-name()="TaxTotal"][1]/*[local-name()="TaxAmount"])'))
        self.assertAlmostEqual(tax, move.amount_tax, places=2)

    def test_import_action_only_on_vendor_bills(self):
        action = self.env.ref('l10n_ae_evatra_ubl.action_evatra_import_incoming')

        def bound_ids(move_type):
            moves = self.env['account.move'].with_context(default_move_type=move_type)
            views = moves.get_views([(False, 'list'), (False, 'form')], {'toolbar': True})['views']
            return [[vals['id'] for vals in view['toolbar'].get('action', [])] for view in views.values()]

        self.assertTrue(all(action.id in ids for ids in bound_ids('in_invoice')))
        self.assertFalse(any(action.id in ids for ids in bound_ids('out_invoice')))
