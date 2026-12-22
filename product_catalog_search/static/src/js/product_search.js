/** @odoo-module **/

import { Component, onWillStart, useState } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useService } from '@web/core/utils/hooks';

export class ProductSearch extends Component {
    static template = 'product_catalog_search.ProductSearch';

    setup() {
        this.orm = useService('orm');
        this.state = useState({ query: '', sortAscending: true, products: [], loading: true });
        onWillStart(async () => {
            this.state.products = await this.orm.searchRead(
                'product.product',
                [],
                ['display_name', 'list_price'],
                { order: 'display_name' }
            );
            this.state.loading = false;
        });
    }

    get filteredProducts() {
        const query = this.state.query.trim().toLocaleLowerCase();
        const products = this.state.products.filter((product) =>
            product.display_name.toLocaleLowerCase().includes(query)
        );
        return products.sort((a, b) =>
            this.state.sortAscending ? a.list_price - b.list_price : b.list_price - a.list_price
        );
    }

    toggleSort() {
        this.state.sortAscending = !this.state.sortAscending;
    }
}

registry.category('actions').add('product_catalog_search.product_search', ProductSearch);
