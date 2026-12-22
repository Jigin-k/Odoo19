POS Numpad Line Delete
======================

Live coding exercise
--------------------

Add a custom button to the Point of Sale product screen numpad. When the
cashier clicks it, remove the currently selected order line. The button should
do nothing when there is no selected line, and all existing numpad actions
should continue to work.

This addon contains one implementation of that exercise. It extends the POS
product screen through the frontend patch API and adds the custom action to the
POS asset bundle.

Acceptance criteria
-------------------

* The POS numpad shows a ``Del Line`` button.
* Clicking it removes the selected order line from the current order.
* Clicking it without a selected line does not raise an error.
* Number, quantity, discount, price, and backspace buttons retain their
  existing behavior.
