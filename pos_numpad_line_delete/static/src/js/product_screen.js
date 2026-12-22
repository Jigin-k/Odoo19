/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";

patch(ProductScreen.prototype, {
    getNumpadButtons() {
        return [
            ...super.getNumpadButtons(),
            {
                value: "remove_line",
                text: _t("Del Line"),
                class: "pos-numpad-remove-line",
            },
        ];
    },

    onNumpadClick(buttonValue) {
        if (buttonValue === "remove_line") {
            const order = this.pos.getOrder();
            const selectedLine = order?.getSelectedOrderline();
            if (selectedLine) {
                order.removeOrderline(selectedLine);
            }
            return;
        }
        return super.onNumpadClick(...arguments);
    },
});
