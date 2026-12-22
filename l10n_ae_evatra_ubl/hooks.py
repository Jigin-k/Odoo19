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
import logging

from odoo.tools import sql

_logger = logging.getLogger(__name__)

# Carry data over from the JSON module (l10n_ae_evatra) when it is in the database,
# so credentials are not retyped and nothing is sent or imported twice.
# "Import Incoming Supplier Invoices" is deliberately left off.
COLUMNS = {
    'res_company': ['environment', 'base_url', 'api_key', 'email', 'company_id', 'business_type',
                    'purchase_journal_id', 'import_from_date', 'last_import_date'],
    'res_partner': ['uuid', 'peppol_id', 'is_peppol', 'endpoint_scheme'],
    'account_move': ['business_type', 'buyer_reference', 'original_invoice_reference',
                     'original_invoice_date'],
}
DOCUMENT_COLUMNS = [
    'name', 'company_id', 'move_id', 'tracking_id', 'document_uuid', 'state', 'sending_result',
    'error_type', 'error_message', 'response_payload', 'pdf_attachment_id', 'xml_attachment_id',
    'direction', 'evatra_invoice_id', 'create_uid', 'create_date', 'write_uid', 'write_date',
]


def post_init_hook(env):
    cr = env.cr
    env.flush_all()
    for table, names in COLUMNS.items():
        for name in names:
            old, new = f'l10n_ae_evatra_{name}', f'evatra_{name}'
            if sql.column_exists(cr, table, old) and sql.column_exists(cr, table, new):
                cr.execute(f'UPDATE {table} SET {new} = {old} WHERE {old} IS NOT NULL')

    old_table = 'l10n_ae_evatra_document'
    if sql.table_exists(cr, old_table):
        columns = ', '.join(c for c in DOCUMENT_COLUMNS
                            if sql.column_exists(cr, old_table, c) and sql.column_exists(cr, 'evatra_document', c))
        # sent_payload is not copied: the old module stored the API key in it.
        cr.execute(f'INSERT INTO evatra_document ({columns}) SELECT {columns} FROM {old_table}')
        _logger.info("Copied %s EVATRA documents from l10n_ae_evatra", cr.rowcount)

    if sql.column_exists(cr, 'account_tax', 'l10n_ae_evatra_tax_category'):
        cr.execute("""UPDATE account_tax SET ubl_cii_tax_category_code = l10n_ae_evatra_tax_category
                       WHERE ubl_cii_tax_category_code IS NULL""")
    env.invalidate_all()
