import { patch } from "@web/core/utils/patch";
import { Navbar } from "@point_of_sale/app/components/navbar/navbar";
import { _t } from "@web/core/l10n/translation";

patch(Navbar.prototype, {
    async openCustomerDisplay() {
        // Default: fall back to placing the window right after the primary
        // display, assuming the second monitor sits directly to its right.
        let left = screen.width;
        let top = 0;
        let width = screen.width;
        let height = screen.height;

        if ("getScreenDetails" in window) {
            try {
                const screenDetails = await window.getScreenDetails();
                const secondScreen = screenDetails.screens.find(
                    (s) => s !== screenDetails.currentScreen
                );
                if (secondScreen) {
                    left = secondScreen.availLeft;
                    top = secondScreen.availTop;
                    width = secondScreen.availWidth;
                    height = secondScreen.availHeight;
                }
            } catch {
                // Permission denied or unsupported: keep the fallback above.
            }
        }

        const features = `left=${left},top=${top},width=${width},height=${height}`;
        // The popup itself requests fullscreen once it loads (see
        // customer_display_patch.js): a fullscreen request only succeeds when
        // triggered by the page's own script, not by the opener here.
        window.open(this.customerDisplayURL, "newWindow", features);
        this.notification.add(_t("PoS Customer Display opened on the second monitor"));
    },
});
