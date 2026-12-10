# Proposed REST API Contract — AI Invoice Matching Agent

**Base Prefix:** `/api/v1`  
**Auth Mechanism:** Server-managed HTTP-only session cookie (`session_id`) + `X-CSRF-Token` header on all state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`).  
**Money Serialization:** All monetary values in JSON are formatted **decimal strings** (e.g., `"162250.00"`).  
**Status:** Proposed contract (Stage 1 design only — no endpoints implemented).

---

## 1. Endpoint Inventory

| Method | URL | Required Role | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/health` | Public | Local health check (app + DB ping) |
| `POST` | `/api/v1/auth/login` | Public | Verify credentials, create session, set HTTP-only cookie + return CSRF token |
| `POST` | `/api/v1/auth/logout` | Any authenticated | Revoke server session & clear cookie |
| `GET` | `/api/v1/auth/me` | Any authenticated | Return current user profile, roles & active session's CSRF token (for memory hydration on reload) |
| `GET` | `/api/v1/admin/users` | `Admin` | List users and assigned roles |
| `POST` | `/api/v1/admin/users` | `Admin` | Create local user account |
| `PATCH` | `/api/v1/admin/users/{user_id}/roles` | `Admin` | Assign/update user roles (`Uploader`, `Reviewer`, `Admin`) |
| `POST` | `/api/v1/invoices/upload` | `Uploader` | Upload PDF, SHA-256 dedupe check, extract, ground & match |
| `GET` | `/api/v1/invoices` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | List invoices with status/vendor/date filters |
| `GET` | `/api/v1/invoices/{id}` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | Full invoice detail, lines, findings, active version |
| `GET` | `/api/v1/invoices/{id}/pdf` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | Stream protected PDF bytes (`inline`) for side-by-side viewer |
| `GET` | `/api/v1/invoices/{id}/evidence` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | Field-level evidence quotes, page numbers, grounding status & RapidFuzz candidates |
| `GET` | `/api/v1/invoices/{id}/extraction-status` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | Extraction attempt history & metadata (raw JSON masked unless Reviewer/Admin) |
| `GET` | `/api/v1/invoices/{id}/matching-runs` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | All versioned matching runs & historical findings |
| `POST` | `/api/v1/invoices/{id}/reprocess` | `Uploader` (own, if `Extraction Failed` only) / `Reviewer` (`!= uploaded_by` for rule rerun) | Re-run extraction (from `Extraction Failed` preserving prior attempts) or re-run rules (after master PO/GRN update) |
| `POST` | `/api/v1/invoices/{id}/corrections` | `Reviewer` (`!= uploaded_by`) | Confirm/edit uncertain or wrong fields; preserves history & re-runs rules |
| `POST` | `/api/v1/invoices/{id}/overrides` | `Reviewer` (`!= uploaded_by`) | Override eligible `PRICE_VARIANCE` finding with evidence + mandatory reason |
| `POST` | `/api/v1/invoices/{id}/approve` | `Reviewer` (`!= uploaded_by`) | Approve whole invoice (requires `Matched`, non-preliminary, 0 open Blockers) |
| `POST` | `/api/v1/invoices/{id}/reject` | `Reviewer` (`!= uploaded_by`) | Reject whole invoice with mandatory reason |
| `GET` | `/api/v1/masters/vendors` | `Reviewer` / `Admin` | List vendor master records |
| `POST` / `PATCH` | `/api/v1/masters/vendors` / `/{id}` | `Admin` | Create/update vendor master |
| `GET` | `/api/v1/masters/hsn-rates` | `Reviewer` / `Admin` | List effective-dated HSN rate rows |
| `POST` / `PATCH` | `/api/v1/masters/hsn-rates` / `/{id}` | `Admin` | Add/update effective-dated HSN rates |
| `GET` / `PATCH` | `/api/v1/admin/config` | `Admin` | View/update configurable financial tolerances |
| `GET` | `/api/v1/audit` | `Admin` | Query global hash-chained audit events |
| `GET` | `/api/v1/invoices/{id}/audit` | `Uploader` (own activity) / `Reviewer` / `Admin` | Invoice-scoped audit timeline |
| `GET` | `/api/v1/stats/dashboard` | Any authenticated (`Uploader`: own; `Reviewer`/`Admin`: all) | Operational counts + *potential overpayment* vs. *verified savings* |

---

## 2. Representative Contracts & Error Responses

### 2.1 `POST /api/v1/auth/login`
- **Request:** `{"username": "reviewer1", "password": "..."}`
- **Response (`200 OK`):** Sets `Set-Cookie: session_id=...; HttpOnly; SameSite=Lax; Path=/`
```json
{
  "user": {"id": 2, "username": "reviewer1", "roles": ["Reviewer"]},
  "csrf_token": "9f8e7d6c...",
  "expires_at": "2026-12-10T17:20:00Z"
}
```
- **Errors:** `401 INVALID_CREDENTIALS`, `403 ACCOUNT_DISABLED`.

### 2.2 `POST /api/v1/invoices/upload`
- **Role:** `Uploader` (requires valid `X-CSRF-Token`)
- **Request:** `multipart/form-data` (`file`: PDF ≤ 15 MB)
- **Validation:** Reject non-PDF MIME/magic bytes, encrypted/scanned/corrupt PDFs with `422 UNSUPPORTED_PDF`. If exact SHA-256 exists and prior invoice is not `Extraction Failed`, returns `200 OK` with `"deduplicated": true` and logs an audit event.
- **Response (`201 Created` or `200 OK` on SHA-256 match):**
```json
{
  "invoice_id": 42,
  "deduplicated": false,
  "status": "Flagged",
  "is_preliminary": false,
  "matching_run_version": 1,
  "findings_summary": {
    "blockers": 1,
    "warnings": 0,
    "info": 0
  }
}
```

### 2.3 `POST /api/v1/invoices/{id}/corrections`
- **Role:** `Reviewer` (`invoice.uploaded_by != current_user.id`) + `X-CSRF-Token`
- **Request:**
```json
{
  "corrections": [
    {
      "field_path": "lines[0].matched_po_line_id",
      "new_value": "12",
      "reason": "Confirmed SKU match against PO-2026-1001 line 1 from PDF"
    }
  ]
}
```
- **Response (`200 OK`):** Preserves prior values/runs, increments `matching_run_version`, returns updated `status`, `is_preliminary`, and new findings (all amounts as decimal strings).
- **Errors:** `403 SELF_APPROVAL_FORBIDDEN`, `403 INSUFFICIENT_ROLE`, `409 TERMINAL_STATUS`.

### 2.4 `GET /api/v1/invoices/{id}` (Money Precision Example)
- **Role:** `Uploader` (own) / `Reviewer` (all) / `Admin` (all, read-only)
- **Response (`200 OK`):**
```json
{
  "id": 42,
  "status": "Flagged",
  "is_preliminary": false,
  "taxable_value": "146200.00",
  "cgst_amount": "0.00",
  "sgst_amount": "0.00",
  "igst_amount": "19380.00",
  "round_off_amount": "0.00",
  "grand_total": "165580.00"
}
```

### 2.5 `POST /api/v1/invoices/{id}/overrides`
- **Role:** `Reviewer` (`invoice.uploaded_by != current_user.id`) + `X-CSRF-Token`
- **Validation:** Only `finding_code == "PRICE_VARIANCE"` is eligible. Attempting to override `MISSING_PO`, `MISSING_GRN`, `ITEM_ABSENT_FROM_PO`, `CUMULATIVE_QTY_EXCEEDED`, `ARITHMETIC_MISMATCH`, `GST_MISMATCH`, `INVALID_GSTIN`, or `CONFIRMED_DUPLICATE` returns `409 NON_OVERRIDABLE_BLOCKER`. Missing `reason` or `evidence_note` returns `422 VALIDATION_ERROR`.
- **Request:**
```json
{
  "matching_finding_id": 108,
  "reason": "Procurement email approval dated 10-Nov-2026 for temporary paper surcharge",
  "evidence_note": "Approval Ref PROC-2026-884"
}
```

### 2.6 `POST /api/v1/invoices/{id}/approve` & `POST /api/v1/invoices/{id}/reject`
- **Role:** `Reviewer` (`invoice.uploaded_by != current_user.id`) + `X-CSRF-Token`
- **Approve Guards:** Executes inside a MySQL transaction with `SELECT ... FOR UPDATE` on the PO/PO lines to prevent concurrent cumulative overbilling. Fails with `409 APPROVAL_BLOCKED` if `status != "Matched"`, `is_preliminary == true`, any unconfirmed critical grounding exists, cumulative approved qty would exceed received qty, or any un-overridden/non-overridable Blocker exists. Fails with `403 SELF_APPROVAL_FORBIDDEN` if `uploaded_by == current_user.id` and `403 INSUFFICIENT_ROLE` if user lacks `Reviewer`.
- **Reject Request:** `{"reason": "Missing PO-2026-1099 and no valid procurement authorization"}` (`422 VALIDATION_ERROR` if blank).

### 2.7 Standard Error Payload (All Error Responses)
Every `4xx`/`5xx` API response uses this uniform JSON envelope (`401 UNAUTHENTICATED`, `403 CSRF_INVALID`, `403 INSUFFICIENT_ROLE`, `403 SELF_APPROVAL_FORBIDDEN`, `404 NOT_FOUND`, `409 INVALID_STATE_TRANSITION`, `409 NON_OVERRIDABLE_BLOCKER`, `409 APPROVAL_BLOCKED`, `422 VALIDATION_ERROR`, `422 UNSUPPORTED_PDF`):
```json
{
  "error_code": "NON_OVERRIDABLE_BLOCKER",
  "message": "Missing PO findings cannot be overridden; add PO-2026-1099 or reject the invoice.",
  "details": {"finding_code": "MISSING_PO"}
}
```
