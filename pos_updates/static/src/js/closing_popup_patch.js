import { patch } from "@web/core/utils/patch";
import { ClosePosPopup } from "@point_of_sale/app/components/popups/closing_popup/closing_popup";
import { parseFloat } from "@web/views/fields/parsers";

patch(ClosePosPopup, {
    props: [...ClosePosPopup.props, "branch_transfer_journal_id?", "branch_transfer_journal_name?"],
});

patch(ClosePosPopup.prototype, {
    getInitialState() {
        const state = super.getInitialState();
        state.transfer_amount = "0";
        return state;
    },
    get showBranchTransfer() {
        return Boolean(this.props.branch_transfer_journal_id);
    },
    async closeSession() {
        const sessionId = this.pos.session.id;
        const transferAmount = this.showBranchTransfer
            ? parseFloat(this.state.transfer_amount || "0")
            : 0;

        await super.closeSession();

        if (transferAmount > 0 && this.pos.session.state === "closed") {
            await this.pos.data.call("pos.session", "create_branch_transfer", [sessionId], {
                amount: transferAmount,
            });
        }
    },
});
