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
from odoo import fields, models


class ResPartner(models.Model):
    """Extend res.partner to store EVATRA and Peppol participant identification details."""
    _inherit = 'res.partner'

    l10n_ae_evatra_uuid = fields.Char(
        string="Evatra Partner UUID",
        copy=False,
        help="Unique identifier of this partner in EVATRA portal.",
    )
    l10n_ae_evatra_peppol_id = fields.Char(
        string="Evatra Peppol ID",
        help="Peppol Participant ID of the partner, e.g. 0235:100400014520003.",
    )
    l10n_ae_evatra_is_peppol = fields.Boolean(
        string="Is Peppol Participant",
        help="Check if this customer/supplier is registered on the Peppol network.",
    )
    l10n_ae_evatra_endpoint_scheme = fields.Char(
        string="Evatra Endpoint Scheme",
        default="0235",
        help="Peppol EAS code / scheme ID. Default '0235' for UAE Tax Identification Number / TRN.",
    )
