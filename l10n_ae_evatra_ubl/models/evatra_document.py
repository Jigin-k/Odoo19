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

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_ae_evatra_ubl.lib.evatra_client import EvatraClient

_logger = logging.getLogger(__name__)

DOCUMENT_STATUS_SELECTION = [
    ('draft', "Draft"),
    ('pending', "Pending"),
    ('processing', "Processing"),
    ('completed', "Completed"),
    ('failed', "Failed"),
    ('rejected', "Rejected"),
]


class EvatraDocument(models.Model):
    """Tracks asynchronous submission status, payloads, and returned artifacts for EVATRA documents."""
    _name = 'evatra.document'
    _inherit = ['mail.thread']
    _description = "EVATRA E-Invoice Document"
    _order = 'create_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(compute='_compute_name', store=True)
    company_id = fields.Many2one(
        comodel_name='res.company', string="Company", required=True, readonly=True,
        default=lambda self: self.env.company)
    move_id = fields.Many2one(
        comodel_name='account.move', string="Invoice/Bill",
        readonly=True, index='btree_not_null', check_company=True,
        # Kept when a draft bill is deleted, so that it is not imported again.
        ondelete='set null')
    currency_id = fields.Many2one(related='move_id.currency_id')

    direction = fields.Selection(
        selection=[('outgoing', "Outgoing (Sent)"), ('incoming', "Incoming (Received)")],
        string="Direction", default='outgoing', required=True, readonly=True, index=True)
    evatra_invoice_id = fields.Char(
        string="Evatra Invoice ID", copy=False, readonly=True, index=True,
        help="ID of the received document in EVATRA (incoming documents only). "
             "Used to avoid importing the same supplier invoice twice.")
    tracking_id = fields.Char(
        string="Evatra Tracking ID", copy=False, readonly=True, index=True,
        help="Unique tracking identifier returned by EVATRA async submission.")
    document_uuid = fields.Char(
        string="Evatra Document UUID", copy=False, readonly=True,
        help="UUID of the processed document in EVATRA.")
    state = fields.Selection(
        selection=DOCUMENT_STATUS_SELECTION, string="Status",
        default='draft', copy=False, readonly=True, tracking=True, index=True)
    queued = fields.Boolean(
        string="Waiting for Automatic Submission", copy=False, readonly=True, index=True,
        help="Set when the invoice was posted with automatic submission on. "
             "A scheduled action sends it right after the posting is saved.")
    sending_result = fields.Char(
        string="Sending Result", copy=False, readonly=True, tracking=True)
    error_type = fields.Char(
        string="Error Type", copy=False, readonly=True)
    error_message = fields.Text(
        string="Error Details", copy=False, readonly=True)

    sent_payload = fields.Text(string="Sent Payload", copy=False, readonly=True)
    response_payload = fields.Text(string="Response Payload", copy=False, readonly=True)

    sent_xml_attachment_id = fields.Many2one(
        comodel_name='ir.attachment', string="Submitted XML", readonly=True, copy=False)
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

            client = doc.company_id._evatra_get_client()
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
                'error_message': str(errors) if errors else False,
            }

            if api_status == 'COMPLETED':
                vals['state'] = 'completed'
            elif api_status in ('FAILED', 'PERMANENT_FAILED', 'SENDING_FAILED'):
                vals['state'] = 'failed'
            elif api_status == 'REJECTED':
                vals['state'] = 'rejected'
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
            },
        }

    def action_fetch_document(self):
        """Fetch PDF and XML from EVATRA API and save as attachments."""
        self.ensure_one()
        if not self.document_uuid:
            raise UserError(_("No EVATRA Document UUID found on this record."))

        client = self.company_id._evatra_get_client()
        res = client.get_document(self.document_uuid, "XML-PDF")

        files = EvatraClient.extract_documents(res)
        pdf_b64 = files.get('PDF') or files.get('GPDF')
        xml_b64 = files.get('XML')
        if not pdf_b64 and not xml_b64:
            raise UserError(_("EVATRA has no PDF or XML file for this document yet."))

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
            },
        }

    def action_retry(self):
        """Retry submitting this invoice to EVATRA."""
        self.ensure_one()
        if self.direction == 'incoming':
            raise UserError(_("Incoming documents are received from EVATRA and cannot be re-submitted."))
        if not self.move_id:
            raise UserError(_("The invoice of this document no longer exists."))
        return self.move_id.action_evatra_submit()

    @api.model
    def _cron_submit_queued(self):
        """Send what the automatic submission could not send right after the posting.

        The posting itself only queues the document and sends it just after the transaction
        is saved. This scheduled action is the safety net, oldest first, for what that missed
        (server restarted, EVATRA unreachable at that moment).
        """
        domain = [('queued', '=', True), ('direction', '=', 'outgoing'), ('state', '=', 'draft')]
        self.env['ir.cron']._commit_progress(remaining=self.search_count(domain))
        self.search(domain, order='id', limit=200)._submit_queued()

    def _submit_queued(self):
        """Submit the queued documents one by one, recording a failure on the document.

        A failure never stops the others and never undoes a posting.
        """
        for doc in self:
            move = doc.move_id
            if not move or move.state != 'posted':
                # Reset to draft or deleted before it was sent: nothing to send.
                doc.unlink()
            else:
                try:
                    with self.env.cr.savepoint():
                        move.with_company(doc.company_id).action_evatra_submit()
                except Exception as exc:  # noqa: BLE001 - one invoice must never stop the others
                    message = exc.args[0] if isinstance(exc, UserError) and exc.args else str(exc)
                    _logger.warning("EVATRA automatic submission of %s failed: %s", move.display_name, message)
                    doc.write({
                        'queued': False,
                        'state': 'failed',
                        'error_type': _("Automatic submission"),
                        'error_message': message,
                    })
                    move.message_post(body=_(
                        "The automatic submission to EVATRA failed. Fix the problem, then use Retry "
                        "on the EVATRA document: %(error)s", error=message))
            if self.env['ir.cron']._commit_progress(1) <= 0:
                break

    @api.model
    def _submit_queued_after_commit(self, doc_ids):
        """Send the documents queued by a posting, once that posting is saved.

        Runs on its own cursor, after the commit: EVATRA is never called inside the posting
        transaction, so a slow or failing API cannot undo or hold back the posting.
        """
        with self.env.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            env['evatra.document'].search([('id', 'in', doc_ids), ('queued', '=', True)])._submit_queued()

    @api.model
    def _cron_poll_status(self):
        """Cron job to query status for all pending or processing documents."""
        domain = [
            ('direction', '=', 'outgoing'),
            ('state', 'in', ('pending', 'processing')),
            ('tracking_id', '!=', False),
        ]
        docs = self.search(domain, limit=50, order='write_date, id')
        self.env['ir.cron']._commit_progress(remaining=len(docs))
        for doc in docs:
            try:
                with self.env.cr.savepoint():
                    doc.action_check_status()
            except Exception as exc:
                _logger.warning("Error polling EVATRA status for doc %s (tracking %s): %s",
                                doc.id, doc.tracking_id, exc)
            self.env['ir.cron']._commit_progress(1)
