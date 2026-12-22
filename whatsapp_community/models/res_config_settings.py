# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    wacloud_default_account_id = fields.Many2one(
        "wacloud.account", related="company_id.wacloud_default_account_id", readonly=False)
    wacloud_log_content = fields.Boolean(
        string="Store WhatsApp Message Content",
        config_parameter="wacloud.log_content", default=True,
        help="Store inbound message bodies and downloaded attachments. "
             "Disable for stricter privacy (statuses and metadata are still kept).")
