/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { ViewButton } from "@web/views/view_button/view_button";
import { ButtonApprovalWidget } from "./button_approval_widget";

// The server is the real enforcement point; this patch only adds the approval
// widget next to guarded object buttons so approvers can act in place.
patch(ViewButton.prototype, {
    setup() {
        super.setup(...arguments);
        this.buttonApproval = useService("buttonApproval");
    },

    get showApproval() {
        const { type, name } = this.props.clickParams || {};
        const record = this.props.record;
        return (
            type === "object" &&
            !!name &&
            !!record &&
            !!record.resId &&
            this.buttonApproval.hasRules(record.resModel)
        );
    },
});

ViewButton.components = { ...(ViewButton.components || {}), ButtonApprovalWidget };
