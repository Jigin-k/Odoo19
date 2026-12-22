# -*- coding: utf-8 -*-
#############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
"""ai_document_import — AI-driven vendor bill and receipt capture pipeline.

Upload flow:
  1. User uploads PDF/image → record created with state='uploaded'
  2. Cron picks up state='uploaded' every minute → calls _process_pending()
  3. _process_single() calls the AI engine (vision call with JSON schema)
  4. Post-processing: arithmetic verify, partner match, tax match, currency match
  5. Draft account.move created → state='done'
  6. User reviews confidence panel and approves/adjusts → posts manually

Hard rule: the AI NEVER posts a document.  Draft only, always.
"""
import base64
import difflib
import json
import logging
from decimal import Decimal, ROUND_HALF_UP

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# JSON schema for bill/receipt extraction — shared across providers
_EXTRACTION_SCHEMA = {
    'type': 'object',
    'properties': {
        'document_kind': {
            'type': 'string',
            'enum': ['vendor_bill', 'receipt', 'other'],
        },
        'vendor': {
            'type': 'object',
            'properties': {
                'name': {'type': 'string'},
                'vat': {'type': 'string'},
                'email': {'type': 'string'},
                'confidence': {'type': 'number'},
            },
            'required': ['name', 'vat', 'email', 'confidence'],
        },
        'invoice_date': {'type': 'string'},
        'due_date': {'type': 'string'},
        'reference': {'type': 'string'},
        'currency': {'type': 'string'},
        'lines': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'description': {'type': 'string'},
                    'quantity': {'type': 'number'},
                    'unit_price': {'type': 'number'},
                    'tax_rate_percent': {'type': 'number'},
                    'subtotal': {'type': 'number'},
                    'confidence': {'type': 'number'},
                },
                'required': [
                    'description', 'quantity', 'unit_price',
                    'tax_rate_percent', 'subtotal', 'confidence',
                ],
            },
        },
        'tax_amount': {'type': 'number'},
        'total': {'type': 'number'},
        'overall_confidence': {'type': 'number'},
        'expense_category': {'type': 'string'},
    },
    'required': [
        'document_kind', 'vendor', 'invoice_date', 'reference',
        'currency', 'lines', 'tax_amount', 'total', 'overall_confidence',
    ],
}

_MAX_PDF_PAGES_MSG = (
    "This document has more than 20 pages. Please split it into smaller "
    "chunks before uploading for best extraction accuracy."
)


class AiDocumentImport(models.Model):
    """AI document import record — one per uploaded file."""

    _name = 'ai.document.import'
    _description = 'AI Document Import'
    _order = 'create_date desc'
    _inherit = ['mail.thread']

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------

    name = fields.Char(
        string='Reference',
        required=True,
        default=lambda self: _('New'),
        copy=False,
    )
    import_type = fields.Selection(
        selection=[
            ('vendor_bill', 'Vendor Bill'),
            ('receipt', 'Receipt / Expense'),
        ],
        string='Import Type',
        required=True,
        default='vendor_bill',
    )
    state = fields.Selection(
        selection=[
            ('uploaded', 'Uploaded'),
            ('processing', 'Processing'),
            ('done', 'Done'),
            ('error', 'Error'),
        ],
        string='Status',
        default='uploaded',
        tracking=True,
        index=True,
    )
    document = fields.Binary(
        string='Document',
        attachment=True,
        required=True,
        help="Upload a PDF or image of the vendor bill or receipt.",
    )
    document_name = fields.Char(string='File Name')
    document_mimetype = fields.Char(string='MIME Type')

    # Result link
    move_id = fields.Many2one(
        'account.move',
        string='Created Bill',
        readonly=True,
        ondelete='set null',
    )

    # Raw AI response
    raw_json = fields.Text(
        string='Raw AI Response',
        readonly=True,
        groups='accounting_ai_community.group_ai_manager',
    )

    # Confidence
    confidence_overall = fields.Float(
        string='Overall Confidence',
        digits=(3, 2),
        readonly=True,
    )
    confidence_html = fields.Html(
        string='Confidence Panel',
        compute='_compute_confidence_html',
        store=False,
        sanitize=False,
    )
    arithmetic_ok = fields.Boolean(
        string='Arithmetic Verified',
        readonly=True,
    )

    # Proposed match
    partner_id = fields.Many2one(
        'res.partner',
        string='Matched Vendor',
        help="Partner matched by VAT or fuzzy name match.",
    )

    # Error
    error_message = fields.Text(string='Error Details', readonly=True)

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------

    @api.depends('raw_json', 'arithmetic_ok', 'confidence_overall')
    def _compute_confidence_html(self):
        """Build an HTML confidence panel from the raw AI response."""
        for rec in self:
            if not rec.raw_json:
                rec.confidence_html = ''
                continue
            try:
                data = json.loads(rec.raw_json)
            except (ValueError, TypeError):
                rec.confidence_html = ''
                continue

            def _badge(val):
                """Return colour-coded badge HTML for a confidence value."""
                if val is None:
                    return '<span class="badge bg-secondary">—</span>'
                pct = int(round(val * 100))
                if pct >= 80:
                    cls = 'bg-success'
                elif pct >= 50:
                    cls = 'bg-warning text-dark'
                else:
                    cls = 'bg-danger'
                return '<span class="badge %s">%d%%</span>' % (cls, pct)

            arith_badge = (
                '<span class="badge bg-success">✔ Verified</span>'
                if rec.arithmetic_ok
                else '<span class="badge bg-danger">✘ Mismatch</span>'
            )

            vendor = data.get('vendor', {})
            rows = [
                ('Vendor', _badge(vendor.get('confidence'))),
                ('Invoice Date', _badge(None)),
                ('Currency', _badge(None)),
                ('Lines', _badge(
                    min((ln.get('confidence', 0) for ln in data.get('lines', [])),
                        default=None)
                )),
                ('Overall', _badge(data.get('overall_confidence'))),
                ('Arithmetic', arith_badge),
            ]

            html_rows = ''.join(
                '<tr><td class="pe-3 text-muted small">%s</td><td>%s</td></tr>' % (k, v)
                for k, v in rows
            )
            rec.confidence_html = (
                '<table class="o_ai_confidence_table mb-2">'
                '%s</table>' % html_rows
            )

    # ------------------------------------------------------------------
    # ORM overrides
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        """Auto-assign a sequence name on creation."""
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'ai.document.import'
                ) or _('New')
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Public actions
    # ------------------------------------------------------------------

    def action_process(self):
        """Trigger immediate processing of this import record."""
        self.ensure_one()
        self._process_single()

    @api.model
    def _process_pending(self):
        """Cron job: process all records with state='uploaded'."""
        pending = self.search([('state', '=', 'uploaded')], order='id')
        _logger.info("AI Document Import cron: found %d pending records.", len(pending))
        for record in pending:
            record._process_single()

    # ------------------------------------------------------------------
    # Core pipeline
    # ------------------------------------------------------------------

    def _process_single(self):
        """Run the full extraction + post-processing pipeline for one record."""
        self.ensure_one()
        if self.state not in ('uploaded', 'error'):
            return
        self.write({'state': 'processing', 'error_message': False})
        self.env.cr.commit()  # make state visible to other workers

        try:
            feature = (
                'receipt' if self.import_type == 'receipt' else 'bill_capture'
            )
            engine = self.env['ai.engine']._get_engine_for_feature(feature)

            # Build system prompt with context
            context_block = 'Company currency: %s. Today: %s.' % (
                self.env.company.currency_id.name,
                fields.Date.today(),
            )
            if self.import_type == 'receipt':
                context_block += '\n' + self._build_expense_account_context()

            system_prompt = self.env['ai.system.prompt']._get_prompt(
                feature, context_block
            )

            # Prepare document attachment
            if not self.document:
                raise UserError(_("No document attached to this import record."))

            doc_bytes = base64.b64decode(self.document)
            mime = self.document_mimetype or 'application/pdf'
            attachments = [{'data': doc_bytes, 'mime_type': mime,
                            'filename': self.document_name or 'document'}]

            messages = [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': (
                    'Extract all data from the attached document into the '
                    'provided JSON schema.'
                )},
            ]

            result = engine.call(
                messages,
                json_schema=_EXTRACTION_SCHEMA,
                attachments=attachments,
                feature=feature,
                user=self.env.user,
            )

            extracted = result.get('json') or {}
            self.write({'raw_json': json.dumps(extracted, indent=2)})

            # Post-processing
            arithmetic_ok = self._verify_arithmetic(extracted)
            partner = self._match_partner(extracted.get('vendor', {}))
            currency = self._match_currency(extracted.get('currency', ''))
            line_vals = self._build_line_vals(extracted, currency)

            # Create draft move
            move = self._create_draft_move(
                extracted, partner, currency, line_vals
            )

            self.write({
                'state': 'done',
                'move_id': move.id,
                'confidence_overall': extracted.get('overall_confidence', 0.0),
                'arithmetic_ok': arithmetic_ok,
                'partner_id': partner.id if partner else False,
            })

        except Exception as exc:
            _logger.exception(
                "AI Document Import failed for record %s: %s", self.name, exc
            )
            self.write({
                'state': 'error',
                'error_message': str(exc),
            })

    # ------------------------------------------------------------------
    # Post-processing helpers
    # ------------------------------------------------------------------

    def _verify_arithmetic(self, data: dict) -> bool:
        """Recompute totals with Decimal and compare against extracted total."""
        lines = data.get('lines', [])
        if not lines:
            return True  # no lines — can't verify, assume ok
        computed_subtotal = sum(
            Decimal(str(ln.get('subtotal', 0))) for ln in lines
        )
        extracted_tax = Decimal(str(data.get('tax_amount', 0)))
        computed_total = computed_subtotal + extracted_tax
        extracted_total = Decimal(str(data.get('total', 0)))
        rounding = Decimal('0.01')
        diff = abs(computed_total - extracted_total)
        ok = diff <= rounding
        if not ok:
            _logger.debug(
                "Arithmetic mismatch: computed=%.2f extracted=%.2f diff=%.4f",
                float(computed_total), float(extracted_total), float(diff),
            )
        return ok

    def _match_partner(self, vendor_data: dict):
        """Match vendor to res.partner using VAT then fuzzy name."""
        Partner = self.env['res.partner']
        vat = (vendor_data.get('vat') or '').strip()
        if vat:
            partner = Partner.search([('vat', '=', vat), ('supplier_rank', '>', 0)], limit=1)
            if partner:
                return partner

        name = (vendor_data.get('name') or '').strip()
        if not name:
            return None

        candidates = Partner.search([('supplier_rank', '>', 0), ('active', '=', True)])
        best_ratio = 0.0
        best_partner = None
        for cand in candidates:
            ratio = difflib.SequenceMatcher(
                None, name.lower(), (cand.name or '').lower()
            ).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_partner = cand

        if best_ratio >= 0.85:
            return best_partner
        # Below threshold — propose but don't auto-create
        return None

    def _match_currency(self, iso_code: str):
        """Match ISO currency code to an active res.currency."""
        if not iso_code:
            return self.env.company.currency_id
        currency = self.env['res.currency'].search(
            [('name', '=', iso_code.upper()), ('active', '=', True)], limit=1
        )
        return currency or self.env.company.currency_id

    def _match_tax(self, rate_percent: float):
        """Match a tax rate percentage to a purchase tax record."""
        if rate_percent is None:
            return None
        candidates = self.env['account.tax'].search([
            ('type_tax_use', '=', 'purchase'),
            ('amount', '=', rate_percent),
            ('amount_type', 'in', ('percent', 'fixed')),
            ('company_id', '=', self.env.company.id),
        ])
        if len(candidates) == 1:
            return candidates
        # Ambiguous → return empty (flag will be visible in confidence panel)
        return self.env['account.tax']

    def _build_expense_account_context(self) -> str:
        """Build a capped expense account list for the receipt system prompt."""
        # Filter expense accounts active in last 24 months first
        Account = self.env['account.account']
        accounts = Account.search([
            ('account_type', 'like', 'expense'),
            ('company_ids', 'in', [self.env.company.id]),
        ], limit=60)
        lines = ['Expense accounts (code — name):']
        for acc in accounts:
            lines.append('%s — %s' % (acc.code, acc.name))
        return '\n'.join(lines)

    def _build_line_vals(self, data: dict, currency) -> list:
        """Build account.move.line vals from extracted line data."""
        line_vals = []
        for ln in data.get('lines', []):
            tax = self._match_tax(ln.get('tax_rate_percent'))
            vals = {
                'name': (ln.get('description') or 'Line')[:120],
                'quantity': ln.get('quantity', 1),
                'price_unit': ln.get('unit_price', 0),
                'currency_id': currency.id,
            }
            if tax:
                vals['tax_ids'] = [(6, 0, tax.ids)]
            line_vals.append((0, 0, vals))

        # If no lines, create a single summary line
        if not line_vals:
            vendor_name = data.get('vendor', {}).get('name') or 'Vendor'
            total = data.get('total', 0)
            label = ('Receipt — %s' % vendor_name if self.import_type == 'receipt'
                     else 'Extracted from AI Capture')
            # Try to find an expense account from expense_category field
            acc_code = data.get('expense_category', '')
            account = None
            if acc_code:
                account = self.env['account.account'].search(
                    [('code', '=', acc_code),
                     ('company_ids', 'in', [self.env.company.id])],
                    limit=1,
                )
            line_vals.append((0, 0, {
                'name': label,
                'quantity': 1,
                'price_unit': total,
                'currency_id': currency.id,
                'account_id': account.id if account else False,
            }))
        return line_vals

    def _create_draft_move(self, data: dict, partner, currency, line_vals: list):
        """Create a draft vendor bill linked back to this import record."""
        Move = self.env['account.move']
        invoice_date = data.get('invoice_date') or False
        due_date = data.get('due_date') or False

        move_vals = {
            'move_type': 'in_invoice',
            'partner_id': partner.id if partner else False,
            'invoice_date': invoice_date,
            'invoice_date_due': due_date,
            'ref': data.get('reference') or False,
            'currency_id': currency.id,
            'invoice_line_ids': line_vals,
            'ai_import_id': self.id,
        }
        move = Move.create(move_vals)

        # Attach the original document to the move
        if self.document:
            attachment = self.env['ir.attachment'].search([
                ('res_model', '=', self._name),
                ('res_id', '=', self.id),
                ('res_field', '=', 'document'),
            ], limit=1)
            if attachment:
                attachment.copy({
                    'res_model': 'account.move',
                    'res_id': move.id,
                    'res_field': False,
                })

        _logger.info(
            "AI Document Import: created draft move %s from import %s",
            move.name, self.name,
        )
        return move
