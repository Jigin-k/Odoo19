/** @odoo-module **/
import { Component, useState, useRef, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { usePopover } from "@web/core/popover/popover_hook";
import { _t } from "@web/core/l10n/translation";

// Panel shown when the approval indicator is clicked: one line per rule with
// Approve / Reject / Retract controls for eligible users.
export class ButtonApprovalPopover extends Component {
    static template = "button_approvals.ButtonApprovalPopover";
    static props = {
        // Reactive widget state ({ spec }); the panel re-renders as decisions
        // are recorded, so multi-step approvals stay usable without reopening.
        state: Object,
        onDecision: Function,
        close: Function,
    };

    get spec() {
        return this.props.state.spec;
    }

    decide(ruleId, decision, approverId) {
        // Keep the popover open so the next step can be approved in place.
        return this.props.onDecision(ruleId, decision, approverId);
    }
}

// Small status indicator injected next to a guarded object button.
export class ButtonApprovalWidget extends Component {
    static template = "button_approvals.ButtonApprovalWidget";
    static props = {
        record: Object,
        method: String,
    };

    setup() {
        this.approval = useService("buttonApproval");
        this.state = useState({ spec: null });
        this.rootRef = useRef("root");
        this.popover = usePopover(ButtonApprovalPopover, { position: "bottom" });
        onWillStart(() => this.load());
    }

    get resModel() {
        return this.props.record.resModel;
    }

    get resId() {
        return this.props.record.resId;
    }

    async load(reload = false) {
        if (!this.resId) {
            this.state.spec = null;
            return;
        }
        this.state.spec = await this.approval.getSpec(
            this.resModel, this.props.method, this.resId, reload);
    }

    // "none" | "pending" | "approved" | "rejected" -> drives icon + color.
    get status() {
        const spec = this.state.spec;
        if (!spec || !spec.rules.length) {
            return "none";
        }
        if (spec.rules.some((r) => r.approvers.some((a) => a.rejected))) {
            return "rejected";
        }
        return spec.approved ? "approved" : "pending";
    }

    get iconClass() {
        return {
            approved: "fa-lock text-success",
            rejected: "fa-lock text-danger",
            pending: "fa-lock text-warning",
            none: "fa-lock text-muted",
        }[this.status];
    }

    get title() {
        return {
            approved: _t("Approved"),
            rejected: _t("Approval rejected"),
            pending: _t("Approval required — click to review"),
            none: _t("Approval"),
        }[this.status];
    }

    async onClick(ev) {
        ev.stopPropagation();
        if (this.popover.isOpen) {
            this.popover.close();
            return;
        }
        // Refresh before opening. Anchor the popover to the widget's own element
        // (a stable ref) rather than the event target, whose currentTarget is
        // nulled once we await.
        await this.load(true);
        this.popover.open(this.rootRef.el, {
            state: this.state,
            onDecision: this.onDecision.bind(this),
        });
    }

    async onDecision(ruleId, decision, approverId) {
        if (decision === "cancel") {
            await this.approval.deleteApproval(ruleId, this.resId, approverId);
        } else {
            await this.approval.setApproval(
                ruleId, this.resId, decision === "approve");
        }
        // Refresh the widget/popover state. The guarded button is enforced
        // server-side, so there is no need to reload the whole record here.
        await this.load(true);
    }
}
