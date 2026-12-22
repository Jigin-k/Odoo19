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
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.addons.l10n_ae_evatra.lib.evatra_client import EvatraClient

_logger = logging.getLogger(__name__)

DOCUMENT_STATUS_SELECTION = [
    ('draft', "Draft"),
    ('pending', "Pending"),
    ('processing', "Processing"),
    ('completed', "Completed"),
    ('failed', "Failed"),
    ('rejected', "Rejected"),
]


class L10nAeEvatraDocument(models.Model):
    """Tracks asynchronous submission status, payloads, and returned artifacts for EVATRA documents."""
    _name = 'l10n.ae.evatra.document'
    _inherit = ['mail.thread']
    _description = "EVATRA E-Invoice Document"
    _order = 'create_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(compute='_compute_name', store=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, readonly=True,
        default=lambda self: self.env.company)
    move_id = fields.Many2one(
        comodel_name='account.move', string="Invoice/Credit Note", required=True,
        readonly=True, index=True, check_company=True)
    currency_id = fields.Many2one(related='move_id.currency_id')

    tracking_id = fields.Char(
        string="Evatra Tracking ID", copy=False, readonly=True, index=True,
        help="Unique tracking identifier returned by EVATRA async submission.")
    document_uuid = fields.Char(
        string="Evatra Document UUID", copy=False, readonly=True,
        help="UUID of the processed document in EVATRA.")
    state = fields.Selection(
        selection=DOCUMENT_STATUS_SELECTION, string="Status",
        default='draft', copy=False, readonly=True, tracking=True, index=True)
    sending_result = fields.Char(
        string="Sending Result", copy=False, readonly=True, tracking=True)
    error_type = fields.Char(
        string="Error Type", copy=False, readonly=True)
    error_message = fields.Text(
        string="Error Details", copy=False, readonly=True)

    sent_payload = fields.Text(string="Sent Payload", copy=False, readonly=True)
    response_payload = fields.Text(string="Response Payload", copy=False, readonly=True)

    pdf_attachment_id = fields.Many2one(
        comodel_name='ir.attachment', string="Evatra PDF Attachment", readonly=True, copy=False)
    xml_attachment_id = fields.Many2one(
        comodel_name='ir.attachment', string="Evatra XML Attachment", readonly=True, copy=False)

    @api.depends('move_id.name', 'tracking_id')
    def _compute_name(self):
        """Compute a user-friendly display name incorporating move name and tracking prefix."""
        for doc in self:
            prefix = doc.move_id.name or _("Document")
            trk = f" ({doc.tracking_id[:8]})" if doc.tracking_id else ""
            doc.name = f"{prefix}{trk}"

    def action_check_status(self):
        """Query EVATRA for document status and update records."""
        for doc in self:
            if not doc.tracking_id:
                raise UserError(_("No Tracking ID available to query EVATRA status."))

            client = doc.company_id._l10n_ae_evatra_get_client()
            res = client.get_document_status(doc.tracking_id)
            doc.response_payload = json.dumps(res, indent=2)

            api_status = (res.get('status') or '').upper()
            doc_id = res.get('documentId') or doc.document_uuid
            sending_res = res.get('sendingResult')
            err_type = res.get('errorType')
            errors = res.get('readableErrors') or res.get('errors') or res.get('errorMessage')
            if isinstance(errors, list):
                errors = "\n".join(str(error) for error in errors)

            vals = {
                'document_uuid': doc_id,
                'sending_result': sending_res,
                'error_type': err_type,
            }

            if errors:
                vals['error_message'] = str(errors)

            if api_status == 'COMPLETED':
                vals['state'] = 'completed'
            elif api_status in ('FAILED', 'PERMANENT_FAILED', 'SENDING_FAILED'):
                vals['state'] = 'failed'
            elif api_status == 'PROCESSING':
                vals['state'] = 'processing'
            elif api_status == 'PENDING':
                vals['state'] = 'pending'

            doc.write(vals)

            if doc.state == 'completed' and doc.document_uuid and not doc.pdf_attachment_id:
                try:
                    doc.action_fetch_document()
                except Exception as exc:
                    _logger.warning("Could not automatically download Evatra document files: %s", exc)

            doc.message_post(body=_(
                "EVATRA status checked: %(state)s (Result: %(res)s)",
                state=doc.state, res=sending_res or api_status or _("N/A"),
            ))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Status Updated"),
                'message': _("Latest EVATRA status fetched successfully."),
                'type': 'success',
                'sticky': False,
            }
        }

    def action_fetch_document(self):
        """Fetch PDF and XML from EVATRA API and save as attachments."""
        self.ensure_one()
        if not self.document_uuid:
            raise UserError(_("No EVATRA Document UUID found on this record."))

        client = self.company_id._l10n_ae_evatra_get_client()
        res = client.get_document(self.document_uuid, "XML-PDF")

        files = EvatraClient.extract_documents(res)
        pdf_b64 = files.get('PDF') or files.get('GPDF')
        xml_b64 = files.get('XML')

        inv_name = (self.move_id.name or "invoice").replace('/', '_')

        if pdf_b64 and not self.pdf_attachment_id:
            pdf_attach = self.env['ir.attachment'].create({
                'name': f"{inv_name}_EVATRA.pdf",
                'type': 'binary',
                'datas': pdf_b64,
                'res_model': 'account.move',
                'res_id': self.move_id.id,
                'mimetype': 'application/pdf',
            })
            self.pdf_attachment_id = pdf_attach.id

        if xml_b64 and not self.xml_attachment_id:
            xml_attach = self.env['ir.attachment'].create({
                'name': f"{inv_name}_EVATRA.xml",
                'type': 'binary',
                'datas': xml_b64,
                'res_model': 'account.move',
                'res_id': self.move_id.id,
                'mimetype': 'application/xml',
            })
            self.xml_attachment_id = xml_attach.id

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Files Fetched"),
                'message': _("EVATRA PDF/XML attachments retrieved successfully."),
                'type': 'success',
                'sticky': False,
            }
        }

    def action_retry(self):
        """Retry submitting this invoice to EVATRA."""
        self.ensure_one()
        return self.move_id.action_l10n_ae_evatra_submit()

    @api.model
    def _cron_poll_status(self):
        """Cron job to query status for all pending or processing documents."""
        docs = self.search([('state', 'in', ('pending', 'processing')), ('tracking_id', '!=', False)], limit=50)
        for doc in docs:
            try:
                doc.action_check_status()
            except Exception as exc:
                _logger.warning("Error polling EVATRA status for doc %s (tracking %s): %s",
                                doc.id, doc.tracking_id, exc)
