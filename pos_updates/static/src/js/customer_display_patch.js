import { patch } from "@web/core/utils/patch";
import { CustomerDisplay } from "@point_of_sale/customer_display/customer_display";

patch(CustomerDisplay.prototype, {
    setup() {
        super.setup();
        // Only force fullscreen when this page was opened as a popup from the
        // POS UI (window.opener is set); a fullscreen request must come from
        // this document's own script to satisfy the browser's user-gesture
        // requirement, a request made by the opener window is ignored.
        if (window.opener) {
            document.documentElement.requestFullscreen?.().catch(() => {});
        }
    },
});
