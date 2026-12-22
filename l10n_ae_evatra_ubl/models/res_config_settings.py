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

from odoo.addons.l10n_ae_evatra_ubl.lib.evatra_client import (
    EVATRA_PROD_URL,
    EVATRA_STAGE_URL,
)


class ResConfigSettings(models.TransientModel):
    """Expose EVATRA UAE E-Invoicing company configuration in General Settings."""
    _inherit = 'res.config.settings'

    evatra_environment = fields.Selection(
        related='company_id.evatra_environment', readonly=False)
    evatra_base_url = fields.Char(
        related='company_id.evatra_base_url', readonly=False)
    evatra_api_key = fields.Char(
        related='company_id.evatra_api_key', readonly=False)
    evatra_email = fields.Char(
        related='company_id.evatra_email', readonly=False)
    evatra_company_id = fields.Char(
        related='company_id.evatra_company_id', readonly=False)
    evatra_business_type = fields.Selection(
        related='company_id.evatra_business_type', readonly=False)
    evatra_auto_submit = fields.Boolean(
        related='company_id.evatra_auto_submit', readonly=False)

    evatra_import_enabled = fields.Boolean(
        related='company_id.evatra_import_enabled', readonly=False)
    evatra_purchase_journal_id = fields.Many2one(
        related='company_id.evatra_purchase_journal_id', readonly=False)
    evatra_import_from_date = fields.Date(
        related='company_id.evatra_import_from_date', readonly=False)
    evatra_last_import_date = fields.Date(
        related='company_id.evatra_last_import_date')

    @api.onchange('evatra_environment')
    def _onchange_evatra_environment(self):
        self.evatra_base_url = (
            EVATRA_PROD_URL if self.evatra_environment == 'production' else EVATRA_STAGE_URL)

    def set_values(self):
        super().set_values()
        company = self.company_id
        if company.evatra_import_enabled and not company.evatra_import_from_date:
            company.evatra_import_from_date = fields.Date.context_today(self)

    def action_evatra_import_incoming(self):
        """Import incoming supplier invoices from EVATRA now."""
        self.ensure_one()
        return self.company_id._evatra_action_import_incoming()

    def action_evatra_test_connection(self):
        """Test authentication with Evatra API."""
        self.ensure_one()
        client = self.company_id._evatra_get_client()
        client.login(force=True)  # raises when the credentials are refused
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Connection Successful"),
                'message': _("Successfully authenticated with EVATRA API (JWT token generated)."),
                'type': 'success',
                'sticky': False,
            },
        }
