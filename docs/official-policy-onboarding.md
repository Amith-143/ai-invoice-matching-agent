# Official Company Policy Corpus Onboarding Procedure (Deccan Retail Pvt Ltd)

**Stage:** Stage 9.5 Readiness Specification  
**Applies to:** `backend/app/rag/` (`document_loader.py`, `ingestion.py`, `store.py`, `security.py`, `service.py`, `api/v1/rag.py`)  
**Policy Rule:** Never fabricate official corporate policies or present synthetic evaluation fixtures as official company documents.

---

## 1. Current Corpus Status & Verified Boundary

- **Active Development/Test Corpus:** Synthetic evaluation fixtures only (`tests/fixtures/rag_corpus/`, `source_kind="synthetic_eval"`), visibly badged in the UI and API as `"Synthetic Evaluation Document — Not Official Company Policy."`.
- **Official Deccan Retail Policies:** Not yet supplied by Deccan Retail Finance / Legal / Procurement. Therefore, **Limitation C remains OPEN** for production operational use until signed-off corporate documents are ingested by an authorized `Admin`.

---

## 2. Verified Technical Controls Already Enforced on Ingestion

1. **Authorization & Transport Security (`api/v1/rag.py`, `rag/service.py`):**
   - Only authenticated `Admin` accounts with a valid HTTP-only session cookie and `X-CSRF-Token` header can invoke `POST /api/v1/rag/documents/ingest` (`Uploader` and `Reviewer` receive `403 INSUFFICIENT_ROLE`).
   - Knowledge upload uses bounded streaming reads (`_read_bounded_upload`) capped at `RAG_MAX_DOC_SIZE_MB` (`15 MB`).
2. **Supported File Formats & Validation (`rag/document_loader.py`):**
   - Accepted extensions: `.pdf`, `.md`, `.txt` (other extensions rejected with `422 UNSUPPORTED_DOCUMENT_FORMAT`).
   - Text/Markdown: UTF-8 validated, null/binary byte rejected (`422 UNSUPPORTED_DOCUMENT`), `[[PAGE N]]` markers preserved, minimum 20 readable characters (`422 EMPTY_DOCUMENT`).
   - PDFs: validated via Stage 4 `read_pdf_bytes()` (`pdf_validator.py` + spawn-isolated `pdf_reader.py`), rejecting encrypted/scanned/malformed PDFs and active content (`/JavaScript`, `/OpenAction`, `/Launch`, `/EmbeddedFiles`), preserving per-page numbers (`page_number`).
3. **Identifier, Path & Storage Safety (`rag/security.py`, `rag/ingestion.py`):**
   - `document_id` checked against `^[A-Za-z0-9][A-Za-z0-9._-]{1,79}$`; `version` checked against `^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$`.
   - Caller filenames stripped via `sanitize_filename` and stored exclusively inside `RAG_STORAGE_DIR/<document_id>/<version>/<sha256><ext>` (`resolve_rag_storage_path` containment + rollback cleanup on SQLite write error).
4. **Access Classification (`allowed_roles_for_classification`):**
   - `"public_internal"` -> `["Uploader", "Reviewer", "Admin"]`
   - `"restricted_reviewer_admin"` -> `["Reviewer", "Admin"]`
   - `"admin_only"` -> `["Admin"]`
5. **Immutable Versioning & Deduplication (`rag/ingestion.py`, `rag/store.py`):**
   - Exact `(document_id, version)` + identical `SHA-256` -> idempotent `duplicate_noop` (0 new chunks).
   - Exact `(document_id, version)` + different `SHA-256` -> rejected with `409 IMMUTABLE_VERSION_CONFLICT` (must increment version).
   - Identical `SHA-256` on an already-current document -> idempotent `duplicate_noop`.
   - New `version` on an existing `document_id` -> atomically flips prior current row (`is_current = 0`, `ingestion_status = 'version_superseded'`) while retaining historical versions (`include_outdated=true`).
6. **Citation Provenance & Prompt-Injection Sanitization:**
   - Every chunk records `document_id`, `filename`, `version`, `source_kind`, `classification`, `section_heading`, `page_start`, `page_end`, and `chunk_sha256`.
   - Untrusted passages are scanned on retrieval (`detect_prompt_injection`) and scrubbed (`sanitize_untrusted_passage_text` -> `[UNTRUSTED_DIRECTIVE_NEUTRALIZED]`) prior to excerpt selection, LLM wrapping (`wrap_untrusted_passage`), and strict verbatim `verify_and_prune_citations()`.

---

## 3. Identified Readiness Gaps Requiring Governance Before Live Corporate Cutover

Inspected directly in `backend/app/schemas/rag.py`, `backend/app/rag/store.py`, and `backend/app/rag/service.py`:

| Requirement | Current Implementation Status | Production Cutover Gap / Action Needed |
| --- | --- | --- |
| **Effective / Expiry Dates** | Dates appear inside document prose/headers only (`Effective Window:`). | `LoadedDocument` and `rag_documents` have no structured `effective_from` or `effective_until` columns or automatic expiry filtering; expired documents must currently be superseded manually by uploading a new version. |
| **MySQL Audit Trail for RAG Admin Actions** | `rag/service.py` & `rag/ingestion.py` emit structured Python logs (`logger.info`) containing IDs, roles, counts, and latency without document body text. | RAG ingestion/version supersession does not yet append tamper-evident rows to MySQL `audit_events` (kept separate intentionally to preserve Stage 8 SQL isolation). Governance must retain application logs or add a dedicated isolated RAG audit log table if compliance requires DB-backed ingestion history. |
| **Rollback / Deprecation Endpoint** | Versioning is append-only (`is_current = 0` on supersession). | No `DELETE` or deactivate HTTP endpoint exists for retiring a document without uploading a replacement version; rollback currently requires `Admin` uploading a corrected `version + 1` (e.g., `v2.1` restoring `v1.0` rules) or archiving/rebuilding the local SQLite index (`data/rag_index/`). |
| **Admin UI Upload Screen** | Supported via backend API (`POST /api/v1/rag/documents/ingest`) only. | The Workbench drawer is strictly read-only (`ragApi.ts`); Admin document onboarding runs via authenticated API client / CLI script with CSRF. |

---

## 4. Mandatory Official-Document Onboarding Checklist (When Supplied by Deccan Retail)

When official Deccan Retail policy files are provided by Finance/Procurement/Legal:

1. **Verify Authenticity & Provenance:** Obtain signed-off PDF (`text`-extractable, non-scanned, zero `/JavaScript`/`/OpenAction`) or UTF-8 `.md`/`.txt` with explicit `[[PAGE N]]` markers, owner sign-off, and effective window.
2. **Assign Required Metadata (`POST /api/v1/rag/documents/ingest`):**
   - `document_id`: Stable canonical policy ID (e.g., `DR-AP-POL`, `DR-GST-STD`, `DR-SUP-KS`).
   - `document_type`: One of `invoice_policy`, `po_policy`, `grn_policy`, `supplier_contract`, `payment_terms`, `price_variance_policy`, `gst_reference`, `approval_policy`, `audit_runbook`.
   - `version`: Semantic/sequential tag (`1.0`, `2.0`). Never reuse an old version for edited bytes.
   - `source`: Authoritative internal reference (e.g., `Deccan Retail Finance SOP Rev 2.0 (2026-04-01)`).
   - `source_kind`: **`approved_policy`** (or **`uploaded_admin_doc`**; **never** reuse `synthetic_eval` for real policies, and **never** ingest synthetic fixtures into the production corporate index alongside official SOPs without clear separation).
   - `classification`: `public_internal`, `restricted_reviewer_admin`, or `admin_only`.
   - `supplier_name`: Exact canonical vendor name when `document_type="supplier_contract"`.
3. **Execute Authenticated Ingestion:** Authenticate as an `Admin` user, fetch `X-CSRF-Token`, submit multipart upload to `POST /api/v1/rag/documents/ingest`, and assert `HTTP 201` (`status="indexed"`).
4. **Post-Ingestion Verification (All 3 Roles):**
   - Call `GET /api/v1/rag/health` (`total_documents`, `current_documents`, `total_chunks`).
   - Call `GET /api/v1/rag/documents` as `Uploader`, `Reviewer`, and `Admin` to verify zero unauthorized classification leakage.
   - Run targeted verification queries via `POST /api/v1/rag/query` confirming exact `document_id`, `version`, `page_start`–`page_end`, `source_kind="approved_policy"`, and absence of `"Synthetic Evaluation Document — Not Official Company Policy."` badge.
5. **Version Update & Rollback Procedure:**
   - **Update:** Ingest the amended text as an incremented `version` with the same `document_id` (`status="indexed"`, `superseded_versions` lists prior current version; `is_current` flips automatically).
   - **Rollback:** Because `(document_id, version)` is immutable, publish the prior approved text under a new incremented version (`v2.1` restoring `v1.0` rules) so audit history stays linear and non-destructive, or restore a verified backup of `data/rag_index/`.
