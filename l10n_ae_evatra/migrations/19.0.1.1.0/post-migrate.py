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

from odoo.tools import sql

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # Move the old VAT category settings to Odoo's fields, which the builder reads.
    # 'S' was only the default, so the standard rate is left for Odoo to determine.
    for old, new in (('l10n_ae_evatra_tax_category', 'ubl_cii_tax_category_code'),
                     ('l10n_ae_evatra_vat_exempt_reason_code', 'ubl_cii_tax_exemption_reason_code')):
        if sql.column_exists(cr, 'account_tax', old) and sql.column_exists(cr, 'account_tax', new):
            cr.execute(f"""UPDATE account_tax SET {new} = {old}
                            WHERE {new} IS NULL AND {old} IS NOT NULL
                              AND l10n_ae_evatra_tax_category != 'S'""")

    # Earlier versions saved the API key inside the stored request.
    cr.execute("""SELECT id, sent_payload FROM l10n_ae_evatra_document
                   WHERE sent_payload LIKE '%"apiKey"%'""")
    for doc_id, payload in cr.fetchall():
        try:
            data = json.loads(payload)
            data.pop('apiKey', None)
            cleaned = json.dumps(data, indent=2)
        except ValueError:
            cleaned = None
        cr.execute("UPDATE l10n_ae_evatra_document SET sent_payload = %s WHERE id = %s", (cleaned, doc_id))
