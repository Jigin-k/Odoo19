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
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AccountTax(models.Model):
    """Extend account.tax with EVATRA / Peppol PINT tax category classification."""
    _inherit = 'account.tax'

    l10n_ae_evatra_tax_category = fields.Selection(
        selection=[
            ('S', "S - Standard Rate (5%)"),
            ('Z', "Z - Zero-Rated (0%)"),
            ('E', "E - Exempt from VAT"),
            ('O', "O - Outside Scope of Tax"),
        ],
        string="Evatra VAT Category",
        default='S',
        help="Peppol PINT tax category code sent to Evatra on invoice lines.",
    )
    l10n_ae_evatra_vat_exempt_reason_code = fields.Char(
        string="Evatra VAT Exempt Reason Code",
        help="Mandatory when the Evatra VAT Category is 'E' (Exempt).",
    )
    l10n_ae_evatra_vat_exempt_reason_text = fields.Char(
        string="Evatra VAT Exempt Reason (Text)",
        help="Human-readable description of exemption reason.",
    )

    @api.constrains('l10n_ae_evatra_tax_category', 'l10n_ae_evatra_vat_exempt_reason_code')
    def _check_l10n_ae_evatra_vat_exempt_reason_code(self):
        """Validate that exempt tax lines provide an exemption reason code as required by Peppol."""
        for tax in self:
            if tax.l10n_ae_evatra_tax_category == 'E' and not tax.l10n_ae_evatra_vat_exempt_reason_code:
                raise ValidationError(_(
                    "Tax '%(tax)s': The Evatra VAT Exempt Reason Code is required when "
                    "the VAT Category is 'E' (Exempt).", tax=tax.display_name,
                ))
