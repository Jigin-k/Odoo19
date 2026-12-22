import { Component, onWillStart, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatCurrency } from "@web/core/currency";

export class QuickSale extends Component {
    static template = "quick_sale.Screen";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.search = useRef("search");
        this.state = useState({
            config: null, customer: null, customerTerm: "", customers: [],
            journalId: false, term: "", products: [], lines: [],
            total: 0, busy: false, lastInvoice: null,
        });
        onWillStart(async () => {
            this.state.config = await this.orm.call("quick.sale", "load_config", []);
            this.reset();
            await this.loadProducts();
        });
    }

    reset() {
        const { customer, journal_id } = this.state.config;
        Object.assign(this.state, {
            customer, customerTerm: customer.name, customers: [],
            journalId: journal_id, term: "", lines: [], total: 0,
        });
    }

    format(amount) {
        return formatCurrency(amount, this.state.config.currency_id);
    }

    async loadProducts() {
        const term = this.state.term.trim();
        const products = await this.orm.call("quick.sale", "search_products", [term]);
        if (term === this.state.term.trim()) {
            this.state.products = products;
        }
        return products;
    }

    async onSearchKey(ev) {
        if (ev.key !== "Enter" || !this.state.term.trim()) {
            return;
        }
        const code = this.state.term.trim();
        const products = await this.loadProducts();
        const product = products.find((p) => p.barcode === code) || (products.length === 1 && products[0]);
        if (product) {
            this.addProduct(product);
            this.state.term = "";
            await this.loadProducts();
        }
    }

    addProduct(product) {
        const line = this.state.lines.find((l) => l.product_id === product.id);
        if (line) {
            line.qty += 1;
        } else {
            this.state.lines.push({
                product_id: product.id, name: product.name, price: product.price,
                qty: 1, discount: 0, stock: product.stock, storable: product.storable,
            });
        }
        this.updateTotal();
        this.search.el.focus();
    }

    removeLine(index) {
        this.state.lines.splice(index, 1);
        this.updateTotal();
    }

    async searchCustomers() {
        this.state.customer = null;
        this.state.customers = await this.orm.call("quick.sale", "search_customers", [this.state.customerTerm]);
        this.updateTotal();
    }

    selectCustomer(customer) {
        Object.assign(this.state, { customer, customerTerm: customer.name, customers: [] });
        this.updateTotal();
    }

    get partnerId() {
        return this.state.customer?.id || this.state.config.customer.id;
    }

    async updateTotal() {
        const request = (this.request || 0) + 1;
        this.request = request;
        const total = this.state.lines.length
            ? await this.orm.call("quick.sale", "get_total", [this.state.lines, this.partnerId])
            : 0;
        if (request === this.request) {
            this.state.total = total;
        }
    }

    async confirm() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const invoice = await this.orm.call("quick.sale", "confirm_sale", [
                this.state.lines, this.partnerId, this.state.journalId,
            ]);
            this.state.lastInvoice = invoice;
            this.notification.add(`${invoice.name} created`, { type: "success" });
            this.reset();
            await this.loadProducts();
        } finally {
            this.state.busy = false;
        }
    }

    openInvoice() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "account.move",
            res_id: this.state.lastInvoice.id,
            views: [[false, "form"]],
        });
    }
}

registry.category("actions").add("quick_sale.screen", QuickSale);
