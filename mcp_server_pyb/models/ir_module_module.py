from odoo import api, models

NATIVE_AI_MODULES = ("ai", "ai_fields", "knowledge")


class IrModuleModule(models.Model):
    _inherit = "ir.module.module"

    @api.model
    def _pyb_installed(self, name):
        return bool(self.sudo().search_count(
            [("name", "=", name), ("state", "=", "installed")]))

    @api.model
    def _pyb_native_ai(self):
        return {name: self._pyb_installed(name) for name in NATIVE_AI_MODULES}
