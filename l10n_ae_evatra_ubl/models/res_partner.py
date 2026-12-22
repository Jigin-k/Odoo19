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
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain


class ResPartner(models.Model):
    """Extend res.partner to store EVATRA and Peppol participant identification details."""
    _inherit = 'res.partner'

    evatra_uuid = fields.Char(
        string="Evatra Partner UUID",
        copy=False,
        help="Unique identifier of this partner in EVATRA portal.",
    )
    evatra_peppol_id = fields.Char(
        string="Evatra Peppol ID",
        help="Peppol Participant ID of the partner, e.g. 0235:100400014520003.",
    )
    evatra_is_peppol = fields.Boolean(
        string="Is Peppol Participant",
        help="Check if this customer/supplier is registered on the Peppol network.",
    )
    evatra_endpoint_scheme = fields.Char(
        string="Evatra Endpoint Scheme",
        default="0235",
        help="Peppol EAS code / scheme ID. Default '0235' for UAE Tax Identification Number / TRN.",
    )

    evatra_missing_info = fields.Text(
        string="Missing E-Invoice Data", compute='_compute_evatra_missing_info',
        help="Details EVATRA needs for this customer and that are not filled in yet.",
    )
    evatra_data_status = fields.Selection(
        selection=[('ok', "Complete"), ('incomplete', "Incomplete")],
        string="E-Invoice Data", compute='_compute_evatra_missing_info',
        search='_search_evatra_data_status',
    )

    def _evatra_get_missing_info(self):
        """Return the list of details EVATRA needs and this contact lacks.

        The invoice carries the commercial partner, so that is the record checked.
        """
        self.ensure_one()
        partner = self.commercial_partner_id
        missing = []
        if not partner.is_company:
            return missing  # individuals are B2C, which is outside the e-invoicing scope
        if not partner.country_id:
            missing.append(_("Country"))
        elif partner.country_code == 'AE':
            if not partner.street:
                missing.append(_("Street"))
            if not partner.city:
                missing.append(_("City"))
            if not partner.state_id:
                missing.append(_("State (Emirate)"))
            if not partner.vat:
                missing.append(_("Tax ID (TRN)"))
        missing += [error['message'] for error in partner._l10n_ae_pint_get_errors()]
        return missing

    @api.depends('country_id', 'street', 'city', 'state_id', 'vat', 'is_company', 'parent_id',
                 'l10n_ae_registration_identifier', 'l10n_ae_registration_identifier_type',
                 'l10n_ae_authority_name', 'l10n_ae_passport_issuing_country_id')
    def _compute_evatra_missing_info(self):
        for partner in self:
            missing = partner._evatra_get_missing_info()
            partner.evatra_missing_info = "\n".join(missing) if missing else False
            partner.evatra_data_status = 'incomplete' if missing else 'ok'

    @api.model
    def _search_evatra_data_status(self, operator, value):
        """Same rules as `_evatra_get_missing_info`: only companies are checked."""
        if operator not in ('=', '!=') or value not in ('ok', 'incomplete'):
            raise UserError(_("Unsupported search on the e-invoice data status."))
        incomplete = Domain('is_company', '=', True) & Domain.OR([
            Domain('country_id', '=', False),
            Domain('country_id.code', '=', 'AE') & Domain.OR([
                Domain('street', '=', False),
                Domain('city', '=', False),
                Domain('state_id', '=', False),
                Domain('vat', '=', False),
            ]),
            Domain('l10n_ae_registration_identifier', '!=', False) & Domain.OR([
                Domain('l10n_ae_registration_identifier_type', '=', 'PAS')
                & Domain('l10n_ae_passport_issuing_country_id', '=', False),
                Domain('l10n_ae_registration_identifier_type', '=', 'TL')
                & Domain('l10n_ae_authority_name', '=', False),
            ]),
        ])
        return incomplete if (value == 'incomplete') == (operator == '=') else ~incomplete
