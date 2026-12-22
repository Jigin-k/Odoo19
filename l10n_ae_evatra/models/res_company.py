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
from odoo.addons.l10n_ae_evatra.lib.evatra_client import EvatraClient, EVATRA_STAGE_URL, EVATRA_PROD_URL


class ResCompany(models.Model):
    """Extend res.company to hold EVATRA UAE E-Invoicing credentials and configuration."""
    _inherit = 'res.company'

    l10n_ae_evatra_environment = fields.Selection(
        selection=[
            ('stage', "Stage (Testing)"),
            ('production', "Production"),
        ],
        string="Evatra Environment",
        default='stage',
        help="Select Stage (api-stage.evatrauae.com) for testing or Production (api.evatrauae.com) for live invoices.",
    )
    l10n_ae_evatra_base_url = fields.Char(
        string="Evatra Base URL",
        default=EVATRA_STAGE_URL,
        help="API Base URL for EVATRA e-invoicing service.",
    )
    l10n_ae_evatra_api_key = fields.Char(
        string="Evatra API Key",
        groups='base.group_system',
        help="API key obtained from the EVATRA portal (Settings > ERP Management > API Management).",
    )
    l10n_ae_evatra_email = fields.Char(
        string="Evatra User Email",
        help="Registered email address of the authorized system user in EVATRA portal.",
    )
    l10n_ae_evatra_company_id = fields.Char(
        string="Evatra Company UUID",
        help="Company UUID identifier assigned in the EVATRA portal (compId).",
    )
    l10n_ae_evatra_business_type = fields.Selection(
        selection=[
            ('B2B', "B2B - Business to Business"),
            ('B2C', "B2C - Business to Consumer"),
            ('B2G', "B2G - Business to Government"),
        ],
        string="Evatra Default Business Type",
        default='B2B',
        help="Default transaction business classification for submitted documents.",
    )

    @api.onchange('l10n_ae_evatra_environment')
    def _onchange_l10n_ae_evatra_environment(self):
        """Update EVATRA base URL when the environment toggles between stage and production."""
        for company in self:
            if company.l10n_ae_evatra_environment == 'production':
                company.l10n_ae_evatra_base_url = EVATRA_PROD_URL
            else:
                company.l10n_ae_evatra_base_url = EVATRA_STAGE_URL

    def _l10n_ae_evatra_get_client(self):
        """Return an EvatraClient configured with this company's credentials."""
        self.ensure_one()
        # The API key is restricted to base.group_system; read it with sudo so
        # accountants can submit without being administrators.
        company = self.sudo()
        return EvatraClient(
            base_url=company.l10n_ae_evatra_base_url,
            api_key=company.l10n_ae_evatra_api_key,
            email=company.l10n_ae_evatra_email,
            company_id=company.l10n_ae_evatra_company_id,
        )
