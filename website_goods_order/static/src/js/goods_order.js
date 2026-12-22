/** @odoo-module **/

document.addEventListener("DOMContentLoaded", () => {
    const page = document.querySelector("#goods-order-page");
    if (!page) {
        return;
    }

    const cartInput = document.querySelector("#cart-json");
    const countLabel = document.querySelector("#cart-item-count");
    const checkout = document.querySelector("#goods-checkout");
    const customerSelect = document.querySelector("#goods-customer");
    const form = document.querySelector("#goods-order-form");
    let cart = {};

    try {
        cart = JSON.parse(page.dataset.initialCart || "{}");
    } catch {
        cart = {};
    }

    const updateCart = () => {
        cartInput.value = JSON.stringify(cart);
        let totalQuantity = 0;
        for (const [productId, quantity] of Object.entries(cart)) {
            totalQuantity += Number(quantity) || 0;
            const product = document.querySelector(`.goods-product[data-product-id="${productId}"]`);
            if (product) {
                product.querySelector(".goods-product-quantity").textContent = quantity;
            }
        }
        for (const product of document.querySelectorAll(".goods-product")) {
            if (!(product.dataset.productId in cart)) {
                product.querySelector(".goods-product-quantity").textContent = "0";
            }
        }
        countLabel.textContent = totalQuantity;
    };

    document.querySelectorAll(".add-goods-product").forEach((button) => {
        button.addEventListener("click", () => {
            const productId = button.closest(".goods-product").dataset.productId;
            cart[productId] = (Number(cart[productId]) || 0) + 1;
            updateCart();
        });
    });

    document.querySelector("#goods-search").addEventListener("input", (event) => {
        const query = event.target.value.trim().toLocaleLowerCase();
        for (const product of document.querySelectorAll(".goods-product")) {
            product.classList.toggle(
                "d-none",
                !product.dataset.productName.toLocaleLowerCase().includes(query)
            );
        }
    });

    document.querySelector("#open-checkout").addEventListener("click", () => {
        if (!Object.keys(cart).length) {
            window.alert("Select at least one product before creating a sales order.");
            return;
        }
        checkout.classList.remove("d-none");
        customerSelect.disabled = false;
        customerSelect.required = true;
        checkout.scrollIntoView({ behavior: "smooth", block: "center" });
    });

    document.querySelector("#cancel-checkout").addEventListener("click", () => {
        checkout.classList.add("d-none");
        customerSelect.disabled = true;
        customerSelect.required = false;
    });

    form.addEventListener("submit", (event) => {
        updateCart();
        if (!Object.keys(cart).length || !customerSelect.value) {
            event.preventDefault();
            window.alert("Select at least one product and a customer before confirming.");
        }
    });

    updateCart();
});
