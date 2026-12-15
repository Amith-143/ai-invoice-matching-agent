[[PAGE 1]]
[SYNTHETIC EVALUATION SOP — RESTRICTED TO REVIEWER & ADMIN — NOT AN OFFICIAL DECCAN RETAIL POLICY]

# Financial Approval Authority & Escalation SOP — Version 1.0
Document ID: DOC-FIN-APP-v1
Classification: Restricted (Reviewer, Admin)

## 1. Separation of Duties and Role Boundaries
Accounts Payable enforces strict role separation:
- Uploader: submits PDF invoices, views own invoices, and may reprocess only Extraction Failed uploads. Uploaders cannot edit invoice fields, override blockers, approve, or reject.
- Reviewer: inspects extracted evidence, applies field corrections, overrides eligible PRICE_VARIANCE blockers, and performs whole-invoice Approve or Reject decisions—strictly provided reviewer_id != uploaded_by (anti-self-approval).
- Admin: holds read-only audit oversight and master-data administration, but cannot approve, reject, or override blockers unless separately assigned Reviewer on another user's upload.

[[PAGE 2]]
## 2. Price Variance Override Criteria and General Escalation Window
Reviewers may override PRICE_VARIANCE when the unit price exceeds max(1% of PO unit price, INR 0.50 floor) ONLY if an authorized email/amendment reference and written reason are recorded in the audit trail.
Clause 2.3 (Conflict Test Fixture): General procurement policy specifies a 5 business days deadline from invoice flagging to lodge emergency freight or vendor rate-card dispute claims. (Note: supplier-specific agreements may stipulate tighter windows.)
