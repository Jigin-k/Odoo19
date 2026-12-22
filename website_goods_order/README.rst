Website Goods Order
===================

Features
--------

* Provides an authenticated website page at ``/goods/order``.
* Lists products of type Goods (``product.product`` records with
  ``type = consu``).
* Supports product-name search and selecting multiple products. Repeated
  clicks increase the requested quantity.
* Lets the user select an existing customer and creates a draft quotation
  through the standard ``sale.order`` model.
* Validates the cart and customer in both the browser and the server.

Access
------

The page is limited to users in the Sales User group. The user must also have
permission to create sales orders and read customers and products. The flow
creates a quotation; it does not confirm the order automatically.
