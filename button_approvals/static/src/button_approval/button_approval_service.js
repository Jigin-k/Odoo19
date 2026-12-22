/** @odoo-module **/
import { registry } from "@web/core/registry";
import { rpcBus } from "@web/core/network/rpc";
import { UPDATE_METHODS } from "@web/core/orm_service";
import { reactive } from "@odoo/owl";

// Shared, synchronously-readable set of models that currently have at least one
// approval rule. Populated asynchronously on start and refreshed when rules
// change, so the ViewButton patch can decide *without* an RPC per button whether
// a given model needs an approval widget.
export const approvalModels = reactive({ set: new Set(), loaded: false });

export const buttonApprovalService = {
    dependencies: ["orm"],
    start(env, { orm }) {
        const specCache = new Map();

        async function loadModels() {
            try {
                const models = await orm.silent.call(
                    "button.approval.rule", "get_approval_rule_models", []);
                approvalModels.set = new Set(models);
            } catch {
                approvalModels.set = new Set();
            } finally {
                approvalModels.loaded = true;
            }
        }
        loadModels();

        function invalidate() {
            specCache.clear();
            loadModels();
        }

        // Re-sync whenever approval rules are created/updated/deleted anywhere.
        rpcBus.addEventListener("RPC:RESPONSE", (ev) => {
            const { model, method } = ev.detail.data.params || {};
            if (model === "button.approval.rule" && UPDATE_METHODS.includes(method)) {
                invalidate();
            }
        });

        return {
            hasRules(model) {
                return approvalModels.set.has(model);
            },
            getSpec(model, method, resId, reload = false) {
                const key = `${model}|${method}|${resId}`;
                if (reload) {
                    specCache.delete(key);
                }
                if (!specCache.has(key)) {
                    specCache.set(key, orm.silent.call(
                        "button.approval.rule", "get_approval_spec",
                        [model, method, resId]));
                }
                return specCache.get(key);
            },
            async setApproval(ruleId, resId, approved) {
                await orm.call("button.approval.rule", "set_approval",
                    [ruleId, resId, approved]);
                specCache.clear();
            },
            async deleteApproval(ruleId, resId, approverId) {
                await orm.call("button.approval.rule", "delete_approval",
                    [ruleId, resId, approverId]);
                specCache.clear();
            },
        };
    },
};

registry.category("services").add("buttonApproval", buttonApprovalService);
