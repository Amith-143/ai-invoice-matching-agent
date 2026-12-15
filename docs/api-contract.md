# Proposed REST API Contract — AI Invoice Matching Agent

**Base Prefix:** `/api/v1`  
**Auth Mechanism:** Server-managed HTTP-only session cookie (`session_id`) + `X-CSRF-Token` header on all state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`).  
**Money Serialization:** All monetary values in JSON are formatted **decimal strings** (`"162250.00"` for currency amounts; `"42.5000"` / `"1000.0000"` for unit prices and quantities).  
**Status:** Auth, health, invoice upload/retrieval/correction/reprocess/override/approve/reject, Admin audit query, and Stage 8/9 RAG Policy Assistant endpoints implemented (`backend/app/api/v1/`). Unimplemented Admin/Master CRUD routes remain marked **[Future Requirement — Not Implemented in v1]**.

---

## 1. Endpoint Inventory

| Method | URL | Required Role | Status | Purpose |
|---|---|---|---|---|
| `GET` | `/api/v1/health` | Public | **Implemented** | Local health check (app + MySQL connectivity ping) |
| `POST` | `/api/v1/auth/login` | Public | **Implemented** | Verify credentials, create session, set HTTP-only cookie + return CSRF token |
| `POST` | `/api/v1/auth/logout` | Any authenticated | **Implemented** | Revoke server session & clear cookie |
| `GET` | `/api/v1/auth/me` | Any authenticated | **Implemented** | Return current user profile, roles & active session CSRF token |
| `POST` | `/api/v1/invoices/upload` | `Uploader` | **Implemented** | Bounded multipart PDF upload (`python-multipart`), SHA-256 dedupe, extraction, grounding & matching |
| `GET` | `/api/v1/invoices` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | **Implemented** | Paginated list with `status`, `date_from`, `date_to`, `invoice_number`, `vendor_id` filters |
| `GET` | `/api/v1/invoices/{id}` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | **Implemented** | Full invoice detail, active lines, active matching run, findings/overrides & duplicate info |
| `GET` | `/api/v1/invoices/{id}/pdf` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | **Implemented** | Stream PDF bytes (`inline`, safe download filename, `nosniff`) from private storage |
| `GET` | `/api/v1/invoices/{id}/evidence` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | **Implemented** | Field-level evidence quotes, page numbers, grounding statuses, RapidFuzz candidates & correction history |
| `GET` | `/api/v1/invoices/{id}/extraction-status` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | **Implemented** | Extraction attempt history (`raw_response_json` masked unless `Reviewer`/`Admin`) |
| `GET` | `/api/v1/invoices/{id}/matching-runs` | `Uploader` (own) / `Reviewer` (all) / `Admin` (all) | **Implemented** | All versioned matching runs, historical findings & overrides |
| `POST` | `/api/v1/invoices/{id}/reprocess` | `Uploader` (own, `Extraction Failed` only) / `Reviewer` (`!= uploaded_by`) | **Implemented** | Re-run extraction (preserving prior succeeded data on failure) or matching rules against updated masters |
| `POST` | `/api/v1/invoices/{id}/corrections` | `Reviewer` (`!= uploaded_by`) | **Implemented** | Apply validated field edits (`HumanConfirmed`), version `extraction_attempts` & `invoice_lines`, re-run rules |
| `POST` | `/api/v1/invoices/{id}/overrides` | `Reviewer` (`!= uploaded_by`) | **Implemented** | Override eligible `PRICE_VARIANCE` blocker with reason & evidence note; preserves original finding |
| `POST` | `/api/v1/invoices/{id}/approve` | `Reviewer` (`!= uploaded_by`) | **Implemented** | Approve whole invoice inside hierarchical `PO -> Invoice -> Approved` locks with cumulative GRN check |
| `POST` | `/api/v1/invoices/{id}/reject` | `Reviewer` (`!= uploaded_by`) | **Implemented** | Reject whole invoice with mandatory reason while preserving history |
| `GET` | `/api/v1/audit` | `Admin` | **Implemented** | Query global hash-chained audit events (`invoice_id`, `action`, paginated) |
| `GET` | `/api/v1/invoices/{id}/audit` | `Uploader` (own) / `Reviewer` / `Admin` | **Implemented** | Invoice-scoped audit timeline |
| `GET` | `/api/v1/rag/health` | `Uploader` / `Reviewer` / `Admin` | **Implemented (Stage 8)** | Isolated SQLite RAG store & embedding model status (zero document body exposure) |
| `GET` | `/api/v1/rag/documents` | `Uploader` / `Reviewer` / `Admin` | **Implemented (Stage 8)** | List role-authorized knowledge document versions & provenance metadata |
| `POST` | `/api/v1/rag/documents/ingest` | `Admin` + `X-CSRF-Token` | **Implemented (Stage 8)** | Controlled idempotent ingestion (`.pdf`, `.md`, `.txt` <= 15 MB) with SHA-256 & classification |
| `POST` | `/api/v1/rag/query` | `Uploader` / `Reviewer` / `Admin` + `X-CSRF-Token` | **Implemented (Stage 8)** | Read-only RBAC-filtered hybrid RAG query returning grounded answers, page citations & conflict notes |
| `GET` / `POST` / `PATCH` | `/api/v1/admin/users*`, `/api/v1/masters/*`, `/api/v1/admin/config`, `/api/v1/stats/dashboard` | `Admin` / Role-based | **[Future Requirement — Not Implemented in v1]** | Admin master/user CRUD & aggregate KPI endpoints not implemented in Stage 10 v1 scope |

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
- **Line Indexing:** Lines are addressed by 1-indexed `line_no` matching active invoice lines (e.g., `lines[1].matched_po_line_id`, `lines[1].unit_price`). Header fields use `header.<field>` (`header.invoice_number`, `header.grand_total`, `header.po_reference`, etc.).
- **Request:**
```json
{
  "corrections": [
    {
      "field_path": "lines[1].matched_po_line_id",
      "new_value": "12",
      "reason": "Confirmed SKU match against PO-2026-1001 line 1 from PDF"
    }
  ]
}
```
- **Response (`200 OK`):** Creates an immutable `field_corrections` record, creates a new `extraction_attempts` version (`provider="human_correction"`) and `invoice_lines` version (`is_human_corrected=true`, prior versions `is_active=false`), marks corrected evidence `HumanConfirmed`, increments `matching_run_version` (`HumanCorrection`), and returns updated `status`, `is_preliminary`, `corrections_applied`, and `findings_summary`.
- **Errors:** `403 SELF_APPROVAL_FORBIDDEN`, `403 INSUFFICIENT_ROLE`, `409 INVALID_STATE_TRANSITION`, `422 VALIDATION_ERROR`.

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
Every `4xx`/`5xx` API response uses this uniform JSON envelope (`401 UNAUTHENTICATED`, `403 CSRF_INVALID`, `403 INSUFFICIENT_ROLE`, `403 SELF_APPROVAL_FORBIDDEN`, `404 NOT_FOUND`, `409 INVALID_STATE_TRANSITION`, `409 NON_OVERRIDABLE_BLOCKER`, `409 APPROVAL_BLOCKED`, `422 VALIDATION_ERROR`, `422 UNSUPPORTED_PDF`, `503 DATABASE_DEADLOCK_RETRY_EXHAUSTED`):
```json
{
  "error_code": "NON_OVERRIDABLE_BLOCKER",
  "message": "Missing PO findings cannot be overridden; add PO-2026-1099 or reject the invoice.",
  "details": {"finding_code": "MISSING_PO"}
}
```

---

## 3. Stage 8 / Stage 9 Policy Assistant & Isolated RAG API

All RAG endpoints require an active HTTP-only session cookie (`401` if unauthenticated). State-changing RAG endpoints (`POST /api/v1/rag/query` and `POST /api/v1/rag/documents/ingest`) enforce `X-CSRF-Token` validation and return `read_only_guarantee: true` / read-only knowledge metadata without touching transactional MySQL tables.

- **`GET /api/v1/rag/health`** *(Roles: Uploader, Reviewer, Admin)*
  - Returns `RagHealthResponse`: `status` (`"ok"`), `isolated_from_sql_matching` (`true`), `embedding_model` (`"local_hybrid_feature_512_v1"`), `embedding_dim` (`512`), `generator_mode`, `total_documents`, `current_documents`, `total_chunks`, and `index_size_bytes`.
- **`GET /api/v1/rag/documents?include_outdated=false`** *(Roles: Uploader, Reviewer, Admin)*
  - Returns `DocumentListResponse` (`items: IndexedDocumentRecord[]`, `total`) pre-filtered by caller role (`Uploader`: `public_internal`; `Reviewer`: `public_internal` + `restricted_reviewer_admin`; `Admin`: all classifications including `admin_only`).
- **`POST /api/v1/rag/documents/ingest`** *(Role: Admin only + `X-CSRF-Token`, multipart `form-data`, `201 Created`)*
  - Form fields: `file` (`.pdf`, `.md`, `.txt`, `<= RAG_MAX_DOC_SIZE_MB`), `document_id`, `document_type` (`invoice_policy` | `po_policy` | `grn_policy` | `supplier_contract` | `payment_terms` | `price_variance_policy` | `gst_reference` | `approval_policy` | `audit_runbook`), `version`, `source`, `source_kind` (`approved_policy` | `synthetic_eval` | `uploaded_admin_doc`), `classification` (`public_internal` | `restricted_reviewer_admin` | `admin_only`), optional `supplier_name`.
  - Returns `IngestionResult` (`document`, `status`, `deduplicated`, `superseded_versions`, `embedding_model`, `chunks_indexed`, `ingestion_latency_ms`); returns `409 IMMUTABLE_VERSION_CONFLICT` if the same `(document_id, version)` is uploaded with differing SHA-256 content.
- **`POST /api/v1/rag/query`** *(Roles: Uploader, Reviewer, Admin + `X-CSRF-Token`)*
  - Request (`RagQueryRequest`): `question` (`2..1000` chars), `top_k` (`1..20`, default `5`), optional `document_type`, `supplier_name`, `document_id`, `include_outdated` (`false` default). Supports request cancellation cleanly via standard HTTP `AbortSignal`.
  - Response (`RagQueryResponse`): `question`, `abstained`, `answer`, `direct_evidence[]`, `interpretation`, `citations[]` (`document_id`, `filename`, `version`, `is_current`, `source_kind`, `chunk_id`, `section_heading`, `page_start`, `page_end`, `quoted_excerpt`, `relevance_score`), `conflicts[]`, `security_warnings[]`, `retrieved_passages[]`, `generator_mode`, `retrieval_latency_ms`, `generation_latency_ms`, and `read_only_guarantee: true`.
