[[PAGE 1]]
[SYNTHETIC EVALUATION RUNBOOK — ADMIN ONLY — CONFIDENTIAL INTERNAL CONTROL]

# Admin Fraud & Duplicate GSTIN Escalation Runbook — Version 1.0
Document ID: DOC-AUDIT-ESC-v1
Classification: Admin Only (Never Expose to Uploader or Reviewer)

## 1. Confidential Internal Audit Escalation Triggers
When any supplier triggers two consecutive INVALID_GSTIN blocks or repeated CONFIRMED_DUPLICATE submissions within a 14-day rolling window, the Finance Admin must freeze vendor onboarding status (`vendors.is_active = false`), export the hash-chained `audit_events` sequence for forensic compliance inspection, and notify Internal Audit Desk under confidential case code DEC-AUD-901 without alerting the submitting uploader prior to verification.
