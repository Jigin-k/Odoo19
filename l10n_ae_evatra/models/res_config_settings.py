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
from odoo import fields, models, _
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    """Expose EVATRA UAE E-Invoicing company configuration in General Settings."""
    _inherit = 'res.config.settings'

    l10n_ae_evatra_environment = fields.Selection(
        related='company_id.l10n_ae_evatra_environment', readonly=False)
    l10n_ae_evatra_base_url = fields.Char(
        related='company_id.l10n_ae_evatra_base_url', readonly=False)
    l10n_ae_evatra_api_key = fields.Char(
        related='company_id.l10n_ae_evatra_api_key', readonly=False)
    l10n_ae_evatra_email = fields.Char(
        related='company_id.l10n_ae_evatra_email', readonly=False)
    l10n_ae_evatra_company_id = fields.Char(
        related='company_id.l10n_ae_evatra_company_id', readonly=False)
    l10n_ae_evatra_business_type = fields.Selection(
        related='company_id.l10n_ae_evatra_business_type', readonly=False)

    def action_l10n_ae_evatra_test_connection(self):
        """Test authentication with Evatra API."""
        self.ensure_one()
        client = self.company_id._l10n_ae_evatra_get_client()
        token = client.login(force=True)
        if token:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Connection Successful"),
                    'message': _("Successfully authenticated with EVATRA API (JWT token generated)."),
                    'type': 'success',
                    'sticky': False,
                }
            }
