[[PAGE 1]]
[SYNTHETIC EVALUATION POLICY — STAGE 8 TEST CORPUS ONLY — NOT AN OFFICIAL DECCAN RETAIL POLICY]

# Purchase Order and Goods Receipt Note Policy — Version 1.0
Document ID: DOC-PO-GRN-v1

## 1. Mandatory Purchase Order Reference
Every goods or standard trade invoice must reference a valid open or partially billed Purchase Order in SQL transactional masters. If the referenced PO is absent from transactional records, matching emits the non-overridable blocker MISSING_PO. Uploaders or procurement officers must register the missing PO before a Reviewer can reprocess matching.

## 2. Goods Receipt Note (GRN) and Partial Delivery Rules
Payment eligibility requires verified accepted quantities across linked Delivery Notes / GRNs.
- If zero accepted GRN rows exist for the referenced PO, matching raises MISSING_GRN (non-overridable).
- Multiple partial deliveries against one PO accumulate across active GRNs by summing accepted_quantity per PO line.

[[PAGE 2]]
## 3. Cumulative Billing Limits Across Multiple Invoices
When calculating cumulative billed quantity against a PO line, only previously Approved invoices plus the current invoice quantity are counted against cumulative accepted GRN quantity. Prior Rejected or Duplicate invoices are excluded from the billed total.
- If prior Approved billed quantity plus current invoice quantity exceeds cumulative accepted GRN quantity, matching raises CUMULATIVE_QTY_EXCEEDED, which is strictly non-overridable.
- If a supplier bills an item whose normalized SKU or item identity is completely absent from the referenced PO lines, matching emits ITEM_ABSENT_FROM_PO (non-overridable).
