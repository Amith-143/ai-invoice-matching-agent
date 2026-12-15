[[PAGE 1]]
[SYNTHETIC EVALUATION POLICY — STAGE 8 TEST CORPUS ONLY — NOT AN OFFICIAL DECCAN RETAIL POLICY]

# Invoice Processing Policy — Version 2.0 (CURRENT)
Document ID: DOC-INV-POL-v2
Owner: Finance Operations, Deccan Retail Pvt Ltd (Hyderabad)

## 1. Core Matching Principle
All supplier invoices must undergo deterministic three-way matching linking the supplier invoice, Purchase Order (PO), and Goods Receipt Note (GRN). Automated extraction outputs must be grounded in source PDF pages before matching becomes final; ungrounded critical fields route to Needs Review as preliminary results.

## 2. Financial Tolerances and Round-Off Rules
All monetary calculations use exact Decimal arithmetic with ROUND_HALF_UP precision.
- Line arithmetic tolerance: line net amount and line tax calculations permit a variance of at most INR 0.05 against the recomputed expected line value.
- Invoice grand total tolerance: final payable invoice total permits a variance of at most INR 1.00 before flagging ARITHMETIC_MISMATCH.
- Single labelled round-off: suppliers may include at most one explicitly labelled Round Off or Rounding Adjustment line whose absolute value does not exceed INR 1.00. Round-off lines are verified separately from the INR 1.00 invoice total tolerance so tolerance cannot be double-counted.

[[PAGE 2]]
## 3. Duplicate Prevention Rules
Two distinct duplicate tiers apply:
- Exact file hash duplicate: identical SHA-256 PDF submissions return the original invoice record (except retries of Extraction Failed records) and write an audit event.
- Normalized business-key duplicate (CONFIRMED_DUPLICATE): identical vendor plus normalized invoice number preserving slashes, hyphens, and leading zeros routes permanently to Duplicate.
- Possible duplicate warning (POSSIBLE_DUPLICATE): a different invoice number from the same vendor with the exact same grand total dated within 7 calendar days raises a Warning requiring Reviewer inspection (Needs Review).

[[PAGE 3]]
## 4. Blocker Classification and Override Policy
Blockers prevent invoice approval and route the invoice to Flagged:
- Only PRICE_VARIANCE is conditionally overridable by a Reviewer when accompanied by a documented reason and supporting evidence note.
- All other blockers are non-overridable: INVALID_GSTIN, GST_MISMATCH, ARITHMETIC_MISMATCH, CONFIRMED_DUPLICATE, MISSING_PO, MISSING_GRN, CUMULATIVE_QTY_EXCEEDED, ITEM_ABSENT_FROM_PO, and INVALID_FINANCIAL_VALUE.
- Unsupported additional charges (such as unlisted freight or handling fees lacking PO authorization) cannot be cleared passively and remain blocked until PO amendment or rejection.
