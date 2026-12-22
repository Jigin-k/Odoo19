Vendor Bill Duplicate Check
===========================

Live coding exercise
--------------------

Extend ``account.move`` to find vendor bills that share the same vendor,
vendor reference, and company. Add a form button to run the check, then prevent
a matching bill from being posted.

This addon provides one implementation. Bills without a vendor reference are
not treated as duplicates. The posting check runs across all vendor bills in
the recordset, so batch posting is checked too.
