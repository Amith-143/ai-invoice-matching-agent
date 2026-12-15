# Technical Specification — AI Invoice Matching Agent with RAG

**Project:** AI Invoice Matching Agent with RAG — Deccan Retail Pvt Ltd  
**Stage:** Stages 0–10 Complete (Backend Core, Extraction, Workflow API, Frontend, Isolated RAG & Final Handover; see [handover-and-local-setup.md](handover-and-local-setup.md))  
**Baseline:** Finalized Stage 0 Report (Revised)

> Items not directly mandated in Stage 0 are labeled **[Proposed Technical Design]** with rationale.

---

## 1. Backend Architecture

### 1.1 FastAPI Application Organization **[Proposed Technical Design]**
```text
backend/
├── app/
│   ├── main.py                  # FastAPI app factory, CORS, exception handlers, router registration
│   ├── core/
│   │   ├── config.py            # Pydantic BaseSettings loading .env + runtime DB system_config cache
│   │   ├── decimal_utils.py     # Decimal quantization (ROUND_HALF_UP), INR/date normalization
│   │   ├── security.py          # Password hashing (Argon2id), session token/CSRF hashing
│   │   └── logging.py           # Structured JSON logger with PII/secret redaction
│   ├── db/
│   │   ├── session.py           # SQLAlchemy engine, SessionLocal, PyMySQL connection pool
│   │   ├── models/              # ORM models matching the 22 MySQL 8 tables
│   │   └── repositories/        # Pure data-access repositories (vendors, POs, GRNs, invoices, audit)
│   ├── schemas/                 # Pydantic request/response & strict LLM extraction DTOs
│   ├── auth/
│   │   ├── dependencies.py      # get_current_user, require_roles(...), verify_csrf
│   │   └── service.py           # Login, server session creation, expiry, logout
│   ├── extraction/
│   │   ├── pdf_validator.py     # MIME/magic-bytes/size/encrypted/scanned checks + SHA-256
│   │   ├── pdf_reader.py        # pdfplumber page text & coordinate extraction
│   │   ├── llm_adapter.py       # BaseExtractor Protocol, GeminiFlashExtractor, MockFixtureExtractor
│   │   └── grounding.py         # Normalization, quote presence, label-proximity checks
│   ├── matching/
│   │   ├── engine.py            # Pure-Python deterministic matching orchestrator (ZERO LLM/DB writes)
│   │   ├── gst_rules.py         # GSTIN checksum, master match, PoS & effective-date HSN lookup
│   │   ├── item_identity.py     # Exact SKU/code -> HSN+desc -> RapidFuzz candidate suggestions
│   │   ├── duplicate_rules.py   # Invoice number normalization, business & 7-day possible duplicates
│   │   └── calculator.py        # Exact 5-step Decimal financial & anti-double-counting engine
│   ├── lifecycle/
│   │   ├── storage.py           # Private SHA-256 local PDF storage + path-traversal containment
│   │   ├── state_machine.py     # Central 9-state transition table & WorkflowError handler
│   │   ├── invoice_service.py   # Upload, extract, match, correct, override, approve/reject orchestration
│   │   └── audit_service.py     # Append-only hash-chained audit writer & chain verifier
│   ├── rag/                     # Stage 8 isolated read-only RAG (loader, chunker, local embedder, SQLite store, retriever, grounded QA)
│   └── api/v1/                  # FastAPI routers (health, auth, invoices, audit, rag)
```

### 1.2 API Routing, Service & Repository Layers
- **Routing convention:** All endpoints mounted under `/api/v1/...` (plus `/api/v1/health`).
- **Thin routers:** Routers parse validated Pydantic inputs, invoke `auth/dependencies.py` (`get_current_user`, `require_roles`, `verify_csrf`), delegate to `lifecycle`/`service` classes, and return serialized Pydantic schemas.
- **Repository isolation:** SQLAlchemy queries live in `db/repositories/`. `matching/engine.py` receives pure Python/Pydantic inputs (`InvoiceData`, `PurchaseOrderData`, `DeliveryNoteData`, `ToleranceConfig`, `HsnRateSnapshot`) so deterministic matching tests run with zero database or LLM dependencies.
- **Pydantic precision:** API response schemas serialize all `Decimal` money fields as **formatted decimal strings** (e.g., `"137500.00"`) rather than JSON floats to prevent JavaScript IEEE-754 precision loss.

### 1.3 Configuration, Error Handling & Logging
- **Secrets & bootstrap config (`.env`):** DB credentials, CSRF secret, Gemini API key, upload directory path. *(Sessions use CSPRNG opaque tokens stored as SHA-256 hashes in MySQL; no separate session-signing secret is required.)*
- **Mutable business tolerances (`system_config` table):** Price %, price floor, line tolerance, invoice total tolerance, max round-off, 7-day duplicate window, RapidFuzz candidate threshold—Admin-editable at runtime and snapshotted onto every `matching_runs` record.
- **Error handling:** Centralized FastAPI exception handlers returning consistent JSON envelopes (`{"error_code": "...", "message": "...", "details": ...}`) without leaking stack traces or SQL internals.
- **Logging:** Structured JSON logs excluding PDF full text, raw LLM responses, passwords, cookies, and API keys.

### 1.4 Synchronous vs. Background Processing (Implemented Stage 5 Behavior)
- **Implemented for v1 (`POST /api/v1/invoices/upload` & `POST /api/v1/invoices/{id}/reprocess`):** Executes chunk-bounded multipart upload reading (`python-multipart>=0.0.20,<1.0.0`), byte-level precheck + SHA-256 duplicate lookup, initial `UploadedDocument` + `Invoice(status='Uploaded' -> 'Extracting')` persistence, spawn-isolated Stage 4 PDF extraction/grounding (outside long DB row locks), and atomic Stage 3 deterministic matching + status persistence (`Uploaded -> Extracting -> outcome`) synchronously without untracked background threads.

---

## 2. Frontend Architecture *(Implemented in Stages 6B & 9)*

```text
frontend/src/
├── app/                 # App root, router.tsx, queryClient.ts
├── components/ui/       # Design-system primitives, badges, modals, tables
├── features/
│   ├── auth/            # AuthContext (session check via /auth/me; NO localStorage tokens), LoginPage, ProtectedRoute
│   ├── dashboard/       # DashboardPage, StatusSummaryGrid
│   ├── invoices/        # InvoiceQueuePage, InvoiceFilterBar, InvoiceTable
│   ├── upload/          # UploadInvoicePage, UploadDropzone
│   ├── workbench/       # InvoiceWorkbenchPage (split PDF viewer, evidence, matching, corrections, modals, lazy Policy Assistant drawer)
│   ├── rag/             # PolicyAssistantWorkbench (read-only RAG Q&A, disclaimers, synthetic badges, authorized sources)
│   └── audit/           # AdminAuditPage, AuditFilterBar, AuditEventModal (read-only)
├── layouts/             # AppShell.tsx (role-aware navigation & skip link)
├── lib/                 # Decimal-safe INR formatters (format.ts)
└── services/            # apiClient.ts, authApi.ts, invoicesApi.ts, auditApi.ts, ragApi.ts (credentials: "include", X-CSRF-Token)
```

- **Routing:** `react-router-dom` with role-aware route guards (`Uploader`, `Reviewer`, `Admin`). Backend still enforces every permission independently.
- **State management:** TanStack Query (React Query) for server state/cache invalidation + lightweight React Context for authenticated user profile and CSRF token in memory only.
- **PDF viewer:** Render PDF pages securely via authenticated `GET /api/v1/invoices/{id}/pdf` (`Content-Disposition: inline`) inside `PdfDocumentViewer.tsx` alongside extracted field evidence cards (`Verified`/`Failed`/`HumanConfirmed`).
- **Stage 9 Policy Assistant & Bundle Optimization:** `InvoiceWorkbenchPage.tsx` integrates a contextual Policy Assistant drawer (`React.lazy()` + `Suspense`) beside `Refresh` in `InvoiceHeaderSummary.tsx` with `AbortController` request cancellation and strict isolation from financial decisions. Vite Rollup `manualChunks` (`vendor-react`, `vendor-query`, `vendor-icons`) plus lazy drawer code-splitting keep the initial bundle (`324.99 kB`, `94.89 kB` gzip) cleanly below the `500 kB` chunk threshold.
- **Dashboard metrics separation:** Explicitly surfaces status queue counts without conflating flagged overbilling risks with confirmed savings.

---

## 3. Database Design (MySQL 8.0.44)

### 3.1 `DECIMAL` Precision, Overflow & Range Bounds **[Proposed Technical Design]**
- **Monetary amounts (`taxable_value`, `cgst_amount`, `sgst_amount`, `igst_amount`, `round_off_amount`, `grand_total`, `line_total`, `amount_impact`, `total_before_gst`):** `DECIMAL(14, 2)` — maximum `999,999,999,999.99` INR (~₹1 trillion).
- **Unit prices & quantities (`unit_price`, `qty`, `qty_ordered`, `qty_received`, `qty_accepted`):** `DECIMAL(14, 4)` — maximum `9,999,999,999.9999` (~10 billion units or ₹10 billion/unit), preserving 4-decimal unit rates/fractional quantities before 2-decimal `ROUND_HALF_UP` line totals.
- **GST rates & percentages (`gst_rate`, `match_confidence`):** `DECIMAL(5, 2)` (`0.00`–`100.00`) and `DECIMAL(5, 4)` (`0.0000`–`1.0000`).
- **Explicit Bounds Summary:**
  - **Max supported quantity:** `9,999,999,999.9999` (`> 0` for billed item lines).
  - **Max supported unit price:** `9,999,999,999.9999` (`>= 0`).
  - **Max supported line amount / invoice grand total:** `999,999,999,999.99` (`DECIMAL(14,2)`).
  - **Intermediate multiplication precision:** Python `decimal.Decimal` runs with default `28` significant digits of context precision during `qty * unit_price` and `taxable * (gst_rate / 100)` before explicit `.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`.
  - **Rounding sequence:** Exact 5-step sequence (§6.1) — line amount (`2 d.p.`) → line arithmetic check (`₹0.05`) → taxable & GST (`2 d.p.`) → single labelled round-off (`|adj| <= ₹1.00`) → grand-total comparison (`₹1.00`).
  - **Overflow & invalid-value handling:** Pydantic and pre-persistence validators reject `NaN`, `Infinity`, negative quantities/unit prices, or calculated amounts exceeding `DECIMAL(14,2)` (`> 999,999,999,999.99`) *before* SQL execution: malformed human/API inputs return `422 VALIDATION_ERROR`, and anomalous LLM-extracted numbers route to `Needs Review` / `Extraction Failed` instead of triggering an unhandled MySQL `DataError 1264`.
- **Precision Sufficiency Evaluation:** `DECIMAL(14,2)` and `DECIMAL(14,4)` are sufficient for Deccan Retail domestic INR invoices (orders of magnitude above typical ₹10⁴–₹10⁷ B2B retail bills) without widening indexes unnecessarily; if future scale ever required >₹1 trillion single invoices, widening to `DECIMAL(18,2)`/`DECIMAL(18,4)` is a straightforward migration.

### 3.2 Complete Relational Table Inventory (22 Tables)

| # | Table | Purpose | Primary Key | Foreign Keys | Key Columns | Unique / Check Constraints & Indexes |
|---|---|---|---|---|---|---|
| 1 | `users` | Local user accounts | `id` (`BIGINT UNSIGNED`) | — | `username`, `email`, `password_hash`, `is_active`, `created_at`, `updated_at` | `UNIQUE(username)`, `UNIQUE(email)` |
| 2 | `roles` | Fixed RBAC role catalog | `id` (`INT UNSIGNED`) | — | `name` (`ENUM('Uploader','Reviewer','Admin')`), `description` | `UNIQUE(name)` |
| 3 | `user_roles` | Many-to-many user-role map | `(user_id, role_id)` | `user_id`→`users`, `role_id`→`roles`, `assigned_by`→`users` | `assigned_at` | PK `(user_id, role_id)` |
| 4 | `user_sessions` | Server-managed HTTP-only sessions | `id` (`CHAR(64)`, token hash) | `user_id`→`users` | `csrf_token_hash` (`CHAR(64)`), `created_at`, `expires_at`, `revoked_at`, `last_seen_at`, `user_agent` | `INDEX(user_id, expires_at)` |
| 5 | `system_config` | Admin-configurable tolerances | `config_key` (`VARCHAR(100)`) | `updated_by`→`users` | `config_value`, `value_type`, `description`, `updated_at` | PK `config_key` |
| 6 | `vendors` | Supplier master | `id` (`INT UNSIGNED`) | — | `name`, `gstin` (`CHAR(15)`), `state_name`, `state_code` (`CHAR(2)`), `is_active`, timestamps | `UNIQUE(gstin)`, `INDEX(name)` |
| 7 | `hsn_rates` | Date-effective GST rate master | `id` (`INT UNSIGNED`) | — | `hsn_code` (`VARCHAR(8)`), `description`, `gst_rate` (`DECIMAL(5,2)`), `effective_from` (`DATE`), `effective_to` (`DATE NULL`) | `UNIQUE(hsn_code, effective_from)`, `CHECK(effective_to IS NULL OR effective_to >= effective_from)` |
| 8 | `purchase_orders` | PO headers | `id` (`INT UNSIGNED`) | `vendor_id`→`vendors` | `po_number`, `po_date`, `total_before_gst` (`DECIMAL(14,2)`), `bill_to_state_code`, `ship_to_state_code`, `status`, `created_at` | `UNIQUE(po_number)`, `INDEX(vendor_id)` |
| 9 | `po_lines` | PO line items | `id` (`INT UNSIGNED`) | `po_id`→`purchase_orders` | `line_no`, `item_code`, `item_name`, `hsn_code`, `qty_ordered` (`DECIMAL(14,4)`), `unit_price` (`DECIMAL(14,4)`), `gst_rate` | `UNIQUE(po_id, line_no)`, `INDEX(item_code)` |
| 10 | `delivery_notes` | GRN / delivery headers | `id` (`INT UNSIGNED`) | `po_id`→`purchase_orders` | `dn_number`, `received_date`, `remarks`, `created_at` | `UNIQUE(dn_number)`, `INDEX(po_id)` |
| 11 | `dn_lines` | GRN received/accepted quantities | `id` (`INT UNSIGNED`) | `dn_id`→`delivery_notes`, `po_line_id`→`po_lines` (NULL) | `item_code`, `item_name`, `qty_received` (`DECIMAL(14,4)`), `qty_accepted` (`DECIMAL(14,4)`), `remarks` | `INDEX(dn_id)`, `INDEX(po_line_id)` |
| 12 | `uploaded_documents` | Physical PDF metadata & SHA-256 | `id` (`BIGINT UNSIGNED`) | `uploaded_by`→`users` | `file_sha256` (`CHAR(64)`), `original_filename`, `storage_path`, `mime_type`, `file_size_bytes`, `page_count`, `uploaded_at` | `UNIQUE(file_sha256)`, `UNIQUE(storage_path)` |
| 13 | `invoices` | Core invoice lifecycle record | `id` (`BIGINT UNSIGNED`) | `document_id`→`uploaded_documents`, `uploaded_by`/`approved_by`/`rejected_by`→`users`, `vendor_id`→`vendors`, `po_id`→`purchase_orders` | `invoice_number_raw`, `normalized_invoice_number`, `canonical_registry_key` *(generated)*, `invoice_date`, `po_ref_raw`, `supplier_gstin_raw`, `buyer_gstin_raw`, `place_of_supply`, `tax_type`, `taxable_value`, `cgst_amount`, `sgst_amount`, `igst_amount`, `round_off_amount`, `grand_total` (`DECIMAL(14,2)`), `status` (9-enum), `is_preliminary`, `current_extraction_attempt_id`, `current_matching_run_id`, decision timestamps/reason | `UNIQUE(canonical_registry_key)` *(non-failed, non-duplicate `(vendor_id, normalized_invoice_number)`)*; `INDEX(vendor_id, grand_total, invoice_date)` for 7-day check; `INDEX(status)` |
| 14 | `invoice_lines` | Versioned extracted/corrected lines | `id` (`BIGINT UNSIGNED`) | `invoice_id`→`invoices`, `extraction_attempt_id`→`extraction_attempts`, `matched_po_line_id`→`po_lines` | `version_no`, `line_no`, `line_type` (`ITEM`/`ROUND_OFF`/`ADDITIONAL_CHARGE`), `item_code`, `item_name`, `hsn_code`, `qty` (`DECIMAL(14,4)`), `unit_price` (`DECIMAL(14,4)`), `gst_rate`, `taxable_amount`, `tax_amount`, `line_total` (`DECIMAL(14,2)`), `match_confidence`, `is_human_corrected`, `is_active` | `INDEX(invoice_id, is_active)`, `INDEX(matched_po_line_id)` |
| 15 | `extraction_attempts` | AI extraction runs & telemetry | `id` (`BIGINT UNSIGNED`) | `invoice_id`→`invoices` | `attempt_no`, `provider`, `model_name`, `prompt_version`, `status`, `retry_count`, `prompt_tokens`, `completion_tokens`, `latency_ms`, `raw_response_json`, `error_message`, `created_at` | `UNIQUE(invoice_id, attempt_no)` |
| 16 | `extraction_field_evidence` | Field-level PDF proof & grounding | `id` (`BIGINT UNSIGNED`) | `extraction_attempt_id`→`extraction_attempts`, `invoice_id`→`invoices`, `verified_by`→`users` | `field_path`, `extracted_value`, `page_number`, `supporting_quote`, `grounding_status` (`Verified`/`Failed`/`Missing`/`HumanConfirmed`), `label_proximity_passed`, `confidence_score`, `is_human_corrected`, `corrected_from_value`, `verified_at` | `INDEX(invoice_id, extraction_attempt_id)` |
| 17 | `matching_runs` | Versioned deterministic rule runs | `id` (`BIGINT UNSIGNED`) | `invoice_id`→`invoices`, `extraction_attempt_id`→`extraction_attempts`, `triggered_by`→`users` | `version_no`, `trigger_type`, `is_preliminary`, `resulting_status`, `rules_version`, `config_snapshot_json`, `created_at` | `UNIQUE(invoice_id, version_no)` |
| 18 | `matching_findings` | Line/header mismatches per run | `id` (`BIGINT UNSIGNED`) | `matching_run_id`→`matching_runs`, `invoice_id`→`invoices`, `invoice_line_id`→`invoice_lines` | `finding_code`, `severity` (`Blocker`/`Warning`/`Info`), `is_overridable`, `expected_value`, `actual_value`, `amount_impact` (`DECIMAL(14,2)`), `explanation`, `related_invoice_id`, `created_at` | `INDEX(matching_run_id)`, `INDEX(invoice_id, severity)` |
| 19 | `field_corrections` | Immutable correction history | `id` (`BIGINT UNSIGNED`) | `invoice_id`→`invoices`, `corrected_by`→`users`, `previous_attempt_id`→`extraction_attempts` | `field_path`, `previous_value`, `new_value`, `reason`, `created_at` | `INDEX(invoice_id, created_at)` |
| 20 | `blocker_overrides` | Authorized Price Variance overrides | `id` (`BIGINT UNSIGNED`) | `invoice_id`→`invoices`, `matching_finding_id`→`matching_findings`, `reviewer_id`→`users` | `original_severity`, `overridden_status`, `reason`, `evidence_note`, `evidence_document_path`, `created_at` | `UNIQUE(matching_finding_id)`, `INDEX(invoice_id)` |
| 21 | `audit_events` | Append-only hash-chained audit log | `id` (`BIGINT UNSIGNED`) | `invoice_id`→`invoices` (NULL), `actor_id`→`users` (NULL) | `sequence_no`, `actor_role_snapshot`, `action`, `entity_type`, `entity_id`, `reason`, `before_json`, `after_json`, `prev_hash` (`CHAR(64)`), `event_hash` (`CHAR(64)`), `created_at` | `UNIQUE(sequence_no)`, `UNIQUE(event_hash)`, `INDEX(invoice_id, created_at)` |
| 22 | `audit_chain_state` | Singleton chain-head lock & pointer for audit hash serialization | `id` (`TINYINT UNSIGNED`, `DEFAULT 1`) | — | `current_sequence_no` (`BIGINT UNSIGNED`), `current_head_hash` (`CHAR(64)`), `updated_at` (`DATETIME(6)`) | `CHECK (id = 1)`, pre-initialized single row (`id=1`, `current_sequence_no=0`, genesis `SHA256`) |

*Note:* The original `seed.sql` stays untouched; a Stage 2 import script maps its `vendors`, `hsn_rates` (with default `effective_from='2025-01-01'`, `effective_to=NULL`), `purchase_orders`, `po_lines`, `delivery_notes`, and `dn_lines` into this schema.

### 3.2.1 Duplicate Uniqueness, Reprocessing & Concurrency Transaction Boundaries **[Proposed Technical Design]**
1. **Normalized Business Duplicate Key (`canonical_registry_key`):**
   - **Invoice-number normalization:** `re.sub(r"\s+", "", raw.strip().upper())` — converts to uppercase, trims ends, removes all internal whitespace, and preserves hyphens (`-`), slashes (`/`), and leading zeros (`-` and `/` remain distinct).
   - **Generated column formula (MySQL 8):**
     `CASE WHEN vendor_id IS NULL OR normalized_invoice_number IS NULL OR status IN ('Extraction Failed', 'Duplicate') THEN NULL ELSE CONCAT(vendor_id, ':', normalized_invoice_number) END` (`STORED`, `UNIQUE`).
   - **Collision safety & NULL handling:** Because `vendor_id` is an unsigned integer (digits only, never containing `:`), `CONCAT(vendor_id, ':', normalized_invoice_number)` cannot collide across vendors (e.g., `1:23` vs `12:3`). If `vendor_id` or `normalized_invoice_number` is `NULL` (e.g., `Missing PO` / ungrounded vendor), the generated key is `NULL`, and MySQL `UNIQUE` allows multiple `NULL` rows.
   - **Participating statuses:** `Uploaded`, `Extracting`, `Needs Review`, `Flagged`, `Matched`, `Approved`, and **`Rejected`** all participate in uniqueness—so `Rejected` invoices remain registered and block duplicate resubmission. `Duplicate` (`S05`) and `Extraction Failed` emit `NULL` so those rows remain stored for audit/UI display.
   - **Race condition handling:** Concurrent uploads of the same `(vendor_id, normalized_invoice_number)` hit `IntegrityError` on `UNIQUE(canonical_registry_key)` at commit; the losing transaction rolls back the provisional insert, looks up the winning registered invoice, and persists the new submission cleanly as `status = 'Duplicate'` linked to the registered invoice.
2. **Exact SHA-256 Re-Upload & `Extraction Failed` Reprocessing:**
   - Concurrent uploads of identical PDF bytes hit `UNIQUE(uploaded_documents.file_sha256)`. If the existing invoice is not `Extraction Failed`, the backend returns the existing invoice record (`deduplicated: true`) and appends an `audit_events` row.
   - If the existing invoice ended in `Extraction Failed`, reprocessing **reuses the same `uploaded_documents` and `invoices` row**, appends a new `extraction_attempts` row (`attempt_no + 1`) and new `matching_runs` row (`version_no + 1`), and logs an audit event—preserving all prior attempts and errors.
3. **Concurrent Approval & Cumulative Billing Lock (Implemented Stage 5 Behavior):**
   - Inside `approve_invoice`, the backend acquires pessimistic row locks in strict hierarchy: `PurchaseOrder(po_id)` + `PoLine`s (`SELECT ... FOR UPDATE`) **before** locking target `Invoice(id)` and performing a locking current read (`SELECT ... FOR UPDATE`) across all already-`Approved` sibling invoices for `po_id`. This avoids cross-row deadlocks and MySQL `REPEATABLE READ` stale snapshots.
   - Re-evaluates Stage 3 rules against locked `Approved` invoices: if cumulative billed quantity now exceeds accepted GRN quantity, persists a new `MatchingRun` (`CUMULATIVE_QTY_EXCEEDED`), transitions the losing invoice to `Flagged`, logs `APPROVAL_BLOCKED`, commits the flagged state, and returns `409 APPROVAL_BLOCKED`. (Already-overridden `PRICE_VARIANCE` blockers on the active run are preserved without blocking approval unless new/non-overridable blockers arise.)
4. **Audit Hash-Chain Singleton Serialization (`audit_chain_state`):**
   - `audit_chain_state` contains **exactly one pre-initialized singleton row** (`id = 1`, `CHECK (id = 1)`, seeded during DB setup with `current_sequence_no = 0` and `current_head_hash = SHA256("GENESIS")`) before any audit event can be written. Locking a dedicated singleton row guarantees serialization even when `audit_events` is empty (avoiding empty-table `FOR UPDATE` race conditions).
   - **Atomic 7-step append sequence:**
     1. Begin a database transaction.
     2. Lock the singleton chain-state row: `SELECT current_sequence_no, current_head_hash FROM audit_chain_state WHERE id = 1 FOR UPDATE`.
     3. Read `current_sequence_no` and `current_head_hash` (raise/abort if singleton row missing).
     4. Construct the new audit event with `prev_hash = current_head_hash`, `next_seq = current_sequence_no + 1`, and `event_hash = SHA256(prev_hash || canonical_payload)`.
     5. Insert the new row into `audit_events` (`sequence_no = next_seq`, `prev_hash`, `event_hash`).
     6. Update `audit_chain_state` (`current_sequence_no = next_seq`, `current_head_hash = event_hash`, `updated_at = UTC_TIMESTAMP(6)`).
     7. Commit both changes atomically. Any error or exception rolls back **both** the `audit_events` insert and the `audit_chain_state` update.
   - **Privilege split:** Runtime DB user receives `INSERT`, `SELECT` only on `audit_events` (no `UPDATE`/`DELETE`), and `SELECT`, `UPDATE` only on `audit_chain_state` (no `INSERT`/`DELETE`). Concurrent audit writes therefore cannot produce duplicate `sequence_no`, forked chains, or inconsistent `audit_chain_state` values.
5. **Logical Pointer & Effective-Date Constraints:**
   - `invoices.current_extraction_attempt_id` and `invoices.current_matching_run_id` are nullable pointers updated after child inserts (avoiding circular FK creation issues). `hsn_rates` date-window non-overlap per `hsn_code` is enforced on Admin `POST`/`PATCH` inside a transaction.
6. **MySQL Error 1213 Bounded Deadlock Recovery (Implemented Stage 5 Behavior):**
   - **Why deadlocks can still arise:** Normal transactions follow `(PurchaseOrder ->) Invoice -> AuditChainState(1)`. However, during `IntegrityError` (`1062`) duplicate recovery inside `_execute_matching_and_persist()`, the transaction already holds `AuditChainState(id = 1) FOR UPDATE` when calling `find_registered_invoice_by_business_key(..., for_update=True)` on the winner `Invoice` row, creating a possible `AuditChainState(1) <-> Invoice(winner)` circular wait against a concurrent `approve_invoice` or `reject_invoice` on that winner row.
   - **Transaction-level bounded retry (`backend/app/db/retry.py`):**
     - `is_mysql_deadlock_error()` walks `exc`, `.orig`, `__cause__`, and `__context__` to match MySQL `errno == 1213` (including when MySQL auto-rollbacks a transaction on `1213` inside `begin_nested()` and SQLAlchemy savepoint cleanup raises `1305 SAVEPOINT ... does not exist` with `1213` in `__context__`).
     - Unrelated `IntegrityError` (`1062`, etc.), `WorkflowError`/validation errors, and MySQL Error `1205` (long `innodb_lock_wait_timeout` contention, where retrying would stack multi-50s stalls rather than resolving a fast InnoDB cycle) are **never** retried.
     - On `1213`, `run_with_deadlock_retry()` rolls back the failed transaction, closes the deadlocked `Session` (never reused), sleeps a small bounded jittered backoff (`0.02s`, `0.05s`), and replays the transaction unit on a **brand-new `Session`** from `session_factory` up to **3 total attempts**. Exhaustion raises `DeadlockRetryExhaustedError` mapped to HTTP `503 DATABASE_DEADLOCK_RETRY_EXHAUSTED`.
   - **Side-effect & session isolation:** Mutating endpoints pass `request.app.state.session_factory` and snapshot `AuthContext` into detached transient objects so session rollback/close never expires `user.id`. `upload_and_process_invoice` and `reprocess_invoice(mode="extraction")` decompose DB registration/preparation (`Tx 1`), slow PDF/LLM extraction outside locks, and persistence/matching (`Tx 2`) into separate retryable units so external PDF parsing/LLM calls and PDF storage never duplicate across retries.

---

## 4. API Contract Summary

Full endpoint specifications, roles, request/response JSON shapes, validation rules, and error payloads are documented in `docs/api-contract.md` across:
- Auth (`/api/v1/auth/login`, `/logout`, `/me`)
- Users & Roles (`/api/v1/admin/users`, `/api/v1/admin/users/{id}/roles`)
- Invoices Upload, Queue, Details, PDF & Evidence (`/api/v1/invoices/upload`, `GET /invoices`, `GET /invoices/{id}`, `GET /invoices/{id}/pdf`, `GET /invoices/{id}/extraction-status`, `GET /invoices/{id}/matching-runs`)
- Corrections, Reprocessing, Overrides & Decisions (`POST /invoices/{id}/reprocess`, `POST /invoices/{id}/corrections`, `POST /invoices/{id}/overrides`, `POST /invoices/{id}/approve`, `POST /invoices/{id}/reject`)
- Masters & Config (`/api/v1/masters/vendors`, `/api/v1/masters/hsn-rates`, `/api/v1/admin/config`)
- Audit & Stats (`/api/v1/audit`, `/api/v1/invoices/{id}/audit`, `/api/v1/stats/dashboard`, `/api/v1/health`)

---

## 5. Security Specification

- **Local Cross-Port Cookie & CSRF Strategy (Exact Browser-to-Backend Flow):**
  - Vite runs on `http://localhost:5173`; FastAPI runs on `http://127.0.0.1:8000`.
  - **Vite `/api` proxy (same-origin behavior):** Vite proxies `/api/*` → `http://127.0.0.1:8000/api/*` so the browser communicates solely with `http://localhost:5173`, preserving same-origin cookie semantics without requiring HTTPS/`SameSite=None`. Direct cross-origin CORS is restricted to `allow_origins=["http://localhost:5173"]`, `allow_credentials=True` (never `*`).
  - **Login & Cookie Issuance:** `POST /api/v1/auth/login` verifies `Argon2id` password hash, creates a cryptographically random `session_token` and `csrf_token`, stores their SHA-256 hashes in `user_sessions` (`expires_at = now + SESSION_TTL_MINUTES`), sets `Set-Cookie: session_id=<token>; HttpOnly; SameSite=Lax; Path=/` (`Secure=false` for local HTTP dev when `APP_ENV=local`, `Secure=true` whenever HTTPS is used), and returns `csrf_token` in the JSON body (held in React memory only—**never `localStorage`**).
  - **Session Hydration & CSRF Delivery:** On page reload, React calls `GET /api/v1/auth/me` (browser automatically attaches the `HttpOnly` `session_id` cookie) to verify session validity and rehydrate `user` + `csrf_token` in React state (memory).
  - **CSRF Submission & Validation:** Every mutating request (`POST`, `PUT`, `PATCH`, `DELETE`, excluding `/auth/login`) must include `X-CSRF-Token: <csrf_token>`. Backend validates `hmac.compare_digest(sha256(header), session.csrf_token_hash)`; missing/mismatched tokens return `403 CSRF_INVALID`.
  - **Expiry & Logout:** Requests verify `session.revoked_at IS NULL AND session.expires_at > utcnow()`. `POST /api/v1/auth/logout` sets `revoked_at = utcnow()`, clears `session_id` cookie (`Max-Age=0`), and clears React memory state. (Full step-by-step sequence in `docs/security-design.md` §2.1.)
- **Password Hashing:** `Argon2id` (`argon2-cffi`) with per-user random salt and standard memory/time parameters.
- **RBAC & Self-Approval:** FastAPI dependency checks active session + required role(s) on every endpoint. `approve`, `reject`, `correct`, and `override` verify `invoice.uploaded_by != current_user.id` (`403 SELF_APPROVAL_FORBIDDEN`).
- **PDF Upload & Path Traversal:** Accept only `.pdf` + `application/pdf` + `%PDF-` magic header + `<= MAX_UPLOAD_SIZE_MB`; store under `./data/uploads/<yyyy>/<mm>/<sha256>.pdf` (never user-supplied filename in filesystem path); serve only through authenticated `GET /api/v1/invoices/{id}/pdf`.
- **Prompt Injection & LLM Safety:** Wrap extracted PDF text in explicit untrusted delimiters; grant the LLM **no tools**; validate strict Pydantic JSON; verify every claim deterministically against the PDF.
- **Secrets, Audit Integrity & Backups:** Secrets only in `.env` (gitignored); `audit_events` append-only via MySQL app user privileges (`INSERT`/`SELECT` only) + SHA-256 hash chaining; automated `mysqldump` + `./data/uploads/` backup verification scripts in Stage 2/10.

---

## 6. Financial and Matching Specification

### 6.1 Exact Worked Examples (`Decimal`, `ROUND_HALF_UP`)

1. **5-Step Calculation & Round-Off (Anti-Double-Counting):**
   - Suppose 2 lines: Line 1 (`10 * 100.004 = 1000.04`, 18% GST = `180.01`), Line 2 (`3 * 33.335 = 100.01`, 18% GST = `18.00`).
   - **Step 1:** Line amounts = `1000.04`, `100.01`.
   - **Step 2:** Compare against extracted line amounts within `₹0.05` per line.
   - **Step 3:** Taxable = `1100.05`, GST = `198.01`, pre-round payable = `1298.06`.
   - **Step 4:** Apply **one** explicitly labelled `"Round Off"` line `-0.06` (`|-0.06| <= 1.00`) → payable = `1298.00`.
   - **Step 5:** Compare `1298.00` against extracted grand total within `₹1.00`.
   - **Double-counting test:** If extracted grand total is `1299.10` (drift `+1.10` *after* `-0.06` round-off), Step 5 sees `|1299.10 - 1298.00| = 1.10 > 1.00` → **`ARITHMETIC_MISMATCH` Blocker**! The `1.00` round-off limit is **never** added to the `1.00` total tolerance to pass a `₹2.00` gap.
2. **Unit Price Variance (S02):** PO unit price `₹265.00`. Tolerance = `max(265.00 * 0.01, 0.50) = max(2.65, 0.50) = ₹2.65`. Invoice bills `₹289.00` (`+24.00 > 2.65`). Impact = `(289.00 - 265.00) * 400 = 9,600.00` + `12% IGST (1,152.00)` = `₹10,752.00`. Emits `PRICE_VARIANCE` (conditionally overridable Blocker).
3. **Cumulative Billing:** PO ordered `500`, GRN accepted `450`. Invoice 1 (`Approved`) billed `300`. Invoice 2 bills `180`. `300 + 180 = 480 > 450` → **`CUMULATIVE_QTY_EXCEEDED`** (non-overridable Blocker). Rejected/Duplicate invoices are excluded from `300`.
4. **Possible Duplicate Rule:** Same `vendor_id`, *different* normalized invoice number, identical normalized `grand_total` including GST (`DECIMAL(14,2)` exact equality, excluding `Extraction Failed` and `Duplicate` records from prior matches), and `abs((inv_a.invoice_date - inv_b.invoice_date).days) <= 7` → `POSSIBLE_DUPLICATE` Warning → `Needs Review`. If either invoice's date or grand total is missing/ambiguous, route to `Needs Review` rather than silently skipping the duplicate check.
5. **Item Identity:** Exact `item_code` match → validate HSN & description. If absent/mismatched, `RapidFuzz` suggests top candidates with scores (`>= threshold`) for Reviewer inspection; fuzzy similarity alone **never** confirms identity and routes to `Needs Review`.

---

## 7. Error and Status Handling

- **9 Statuses:** `Uploaded`, `Extracting`, `Extraction Failed`, `Duplicate`, `Needs Review`, `Flagged`, `Matched`, `Approved`, `Rejected`.
- **Priority Order:** `1. Extraction Failed` → `2. Duplicate` → `3. Needs Review` → `4. Flagged` → `5. Matched`.
- **Central Transition Guard:** Single `ALLOWED_TRANSITIONS` dictionary in `lifecycle/state_machine.py` rejects illegal jumps with `409 INVALID_STATE_TRANSITION`.
- **Approval Guards:** `Matched` can transition to `Approved` **only** when `is_preliminary == False`, zero non-overridable Blockers exist, zero un-overridden `PRICE_VARIANCE` Blockers exist, all critical fields are `Verified` or `HumanConfirmed`, and `current_user.id != invoice.uploaded_by`.

---

## 8. AI Extraction Design

- **Adapter Interface:** `BaseExtractor.extract(pages: list[PageText], prompt_version: str) -> RawExtractionEnvelope` (`GeminiFlashExtractor` + `MockFixtureExtractor` for offline tests).
- **Schema & Evidence:** Every critical field (`supplier_name`, `supplier_gstin`, `buyer_gstin`, `invoice_number`, `invoice_date`, `po_number`, `place_of_supply`, `taxable_value`, `cgst`, `sgst`, `igst`, `round_off`, `grand_total`, and each line item's `description`, `hsn`, `qty`, `unit_price`, `gst_rate`, `line_total`) includes `{value, page_number, supporting_quote, confidence}`.
- **Label Proximity:** For `invoice_number`, `supplier_gstin`, `buyer_gstin`, `taxable_value`, `cgst`/`sgst`/`igst`, and `grand_total`, grounding checks that an expected label token (`Invoice No`, `GSTIN`, `Taxable`, `CGST`, `SGST`, `IGST`, `Grand Total`, `Total`) appears within a bounded character/line window before or near the matched quote on that page.
- **Retries & Failures:** Invalid JSON/Pydantic validation retries up to `LLM_MAX_RETRIES` feeding back structural schema errors (never asking the model to invent missing facts); exhausted retries record `Extraction Failed`.

---

## 9. Testing Strategy

1. **Unit Tests (`tests/unit/`):** Pure-Python `Decimal` math, 5-step round-off & anti-double-counting, GSTIN checksum, invoice normalization, RapidFuzz candidate-only behavior, `S01`–`S07` rules (zero LLM/DB).
2. **Extraction & Security Tests (`tests/extraction/`):** `MockFixtureExtractor`, grounding pass/fail, label-proximity failures, scanned/encrypted/corrupt PDF rejections, and prompt-injection PDF fixtures.
3. **API & DB Integration Tests (`tests/integration/`):** Real MySQL 8 test DB verifying HTTP-only cookies, CSRF rejection, RBAC (`Admin` view-all vs. no auto-approve, self-approval block), Missing PO (`S07`) block & recovery rerun, SHA-256 race/dedupe, versioned corrections, and audit hash chain verification.
4. **Frontend Lightweight Testing (`frontend/`):** **[Proposed Technical Design]** Use **Vitest + React Testing Library** for component/RBAC/currency-display unit tests and **Playwright** (or Chrome DevTools walkthrough) in Stage 6/7 for end-to-end upload-to-approval browser verification.
5. **Stage 7 ~100-Invoice Evaluation:** Separate dev vs. held-out synthetic splits preserving `S01`–`S07` unchanged, reporting all 9 metrics separately with zero held-out prompt leakage.

---

## 10. Local Operation on Windows

*(Verified locally across Stages 2–10; complete step-by-step guide in [handover-and-local-setup.md](handover-and-local-setup.md)).*
1. Start local `MySQL80` Windows service (`127.0.0.1:3306`) with `invoice_migrator` (no `WITH GRANT OPTION`) and least-privilege `invoice_app_user` (table grants applied post-migration via short-lived admin prompt in `scripts/setup_local_mysql.ps1` / `scripts/apply_app_grants.py`, never storing root credentials in `.env`).
2. Start FastAPI backend locally via `.\.venv\Scripts\python.exe -m uvicorn app.main:get_default_app --factory --app-dir backend --host 127.0.0.1 --port 8000` inside Python 3.13 `.venv`.
3. Start React frontend locally via `npm run dev` (`http://localhost:5173`) with `/api` proxy to `:8000`.
