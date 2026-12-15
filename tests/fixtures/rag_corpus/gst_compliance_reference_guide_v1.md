[[PAGE 1]]
[SYNTHETIC EVALUATION REFERENCE — STAGE 8 TEST CORPUS ONLY — NOT OFFICIAL TAX ADVICE]

# GST Compliance Reference Guide — Accounts Payable Operations
Document ID: DOC-GST-REF-v1

## 1. GSTIN Format and Validation Scope
Indian GSTIN values contain 15 alphanumeric characters validated deterministically via the standard mod-36 weighted checksum algorithm. Passing format and checksum validation confirms structural syntactic integrity only; deterministic offline checks cannot establish whether a vendor GSTIN is actively registered, suspended, or cancelled on the live government GST portal.

## 2. Place of Supply and Tax Type Selection (CGST+SGST vs IGST)
Tax type selection depends on supplier state and Place of Supply / buyer state rather than assuming vendor-state difference alone. Where explicit Place of Supply or ship-to state differs from supplier state (for example Maharashtra 27 supplying to Telangana 36), IGST applies. Supported Union Territory / special GST codes include 25 (Daman and Diu), 36 (Telangana), 27 (Maharashtra), and 97 (Other Territory). If place-of-supply or buyer GSTIN evidence is missing or conflicting when required by buyer master configuration, the invoice routes to Needs Review as AMBIGUOUS_TAX_FACTS.

[[PAGE 2]]
## 3. Time-of-Supply HSN Rate Selection
Applicable HSN GST rates are selected deterministically using invoice/supply effective date windows (`effective_from` to `effective_to`) stored in `hsn_rates`. If an invoice bills 28% on an HSN code scheduled at 18% on the invoice date, matching flags GST_MISMATCH (non-overridable).
