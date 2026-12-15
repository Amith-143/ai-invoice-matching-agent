# System Architecture — AI Invoice Matching Agent with RAG

**Company:** Deccan Retail Pvt Ltd, Hyderabad, Telangana, India  
**Stage:** Stages 0–10 Complete (`Stage 10 Final Delivery & Handover`; see [handover-and-local-setup.md](handover-and-local-setup.md))  
**Core Principle:** *LLM extracts. SQL retrieves transactional records. RAG retrieves knowledge documents. Python decides. Humans approve.*

---

## 1. System Overview

The **AI Invoice Matching Agent** is a local-only, human-in-the-loop financial control workbench. It automates three-way verification across:
1. **Supplier Invoice PDF** (uploaded by an `Uploader`)
2. **Purchase Order (PO)** (stored in MySQL 8)
3. **Goods Receipt Note / Delivery Note (GRN)** (stored in MySQL 8)

The system extracts structured invoice fields with page-and-quote citations, deterministically verifies that those quotes appear in the source PDF, runs exact `Decimal` three-way matching and GST rules against MySQL records, and routes invoices to human reviewers (`Reviewer`) for confirmation, correction, eligible price-variance override, or final whole-invoice approval/rejection.

In **Stages 8–9** (strictly after the core matching system passes Stage 7 acceptance), an isolated **RAG module** will assist reviewers by retrieving cited passages from supplier contracts, purchasing policies, invoice-processing policies, and GST reference documents—without ever modifying SQL queries, financial calculations, or approval states.

---

## 2. Architecture Style and Rationale

- **Style:** Modular Monolith Backend (**FastAPI**) + Single-Page Operational Frontend (**React + Vite + TypeScript**) + Relational Persistence (**MySQL 8**), running as local processes on Windows.
- **Why Modular Monolith over Microservices:**
  - Single-company local Windows deployment without Docker has zero need for distributed service orchestration, message brokers, or separate network hops.
  - Strict internal Python module boundaries (`extraction`, `grounding`, `matching`, `lifecycle`, `auth`, `audit`, and later `rag`) preserve clean separation of concerns without operational complexity.
- **Why Strict Separation of Probabilistic vs. Deterministic Layers:**
  - LLMs can vary across runs and are vulnerable to prompt injection embedded in untrusted supplier PDFs.
  - Putting all financial math, duplicate checks, GST checks, and state transitions in pure Python (`Decimal`) backed by MySQL constraints guarantees repeatability and auditability.

---

## 3. Frontend / Backend / Database Architecture

```mermaid
flowchart TB
    subgraph Client["Local Browser (http://localhost:5173)"]
        UI["React + Vite + TypeScript Workbench"]
    end

    subgraph Backend["FastAPI Backend (http://127.0.0.1:8000)"]
        API["REST Routers + Cookie Auth + CSRF + RBAC"]
        LC["Lifecycle State Machine & Versioning Service"]
        PDF["PDF Validator + pdfplumber + Grounding Verifier"]
        LLM["Swappable LLM Adapter (Gemini Flash / Mock)"]
        RULE["Deterministic Python Rules Engine (Decimal)"]
        AUD["Append-Only Hash-Chained Audit Service"]
        RAG["Future RAG Module (Stages 8-9 Only, Isolated)"]
    end

    subgraph Storage["Local Persistence & Filesystem"]
        DB["MySQL 8.0.44 (127.0.0.1:3306)"]
        FS["Local Protected PDF Upload Directory (./data/uploads)"]
        VDB["Future Local Vector Store (Stages 8-9 Only)"]
    end

    UI -->|"HTTP + HTTP-only Cookie + X-CSRF-Token"| API
    API --> LC
    LC --> PDF
    PDF --> LLM
    LC --> RULE
    RULE -->|"SQLAlchemy + PyMySQL (DECIMAL)"| DB
    LC --> AUD
    AUD --> DB
    API -->|"Read/Write PDFs outside web root"| FS
    API -.->|"Stages 8-9 Read-Only Policy Q&A"| RAG
    RAG -.->|"Stages 8-9"| VDB
```

---

## 4. Component Responsibilities

| Component | Responsibility | Explicit Non-Responsibilities |
|---|---|---|
| **React + Vite + TS Frontend** | Operational workbench: login, upload, queue filtering, side-by-side PDF & evidence viewer, RapidFuzz candidate selection, field corrections, Price Variance override form, whole-invoice approve/reject, audit drawer, Admin master/user/config screens | Never stores tokens in `localStorage`; never performs authoritative financial math or authorization checks |
| **FastAPI Auth & RBAC Layer** | Server-managed sessions in MySQL, HTTP-only cookies, CSRF verification, password hashing, backend role checks (`Uploader`, `Reviewer`, `Admin`), self-approval prevention | Never trusts frontend role flags |
| **PDF Validator & Grounding Verifier** | File validation (extension, MIME, magic bytes, size), SHA-256 hashing, `pdfplumber` text extraction, scanned/encrypted/corrupt rejection, quote normalization & page/label-proximity verification | Never calls an LLM; never modifies financial rules |
| **Swappable LLM Adapter** | `BaseExtractor` interface with `GeminiFlashExtractor` and `MockFixtureExtractor`; untrusted-PDF prompt framing; strict Pydantic output schema; logs tokens, latency, prompt version, retries, raw JSON | **Zero tools**; never writes to MySQL; never computes totals; never approves or flags invoices |
| **Deterministic Rules Engine** | Pure-Python `Decimal` (`ROUND_HALF_UP`) calculations: 5-step arithmetic & single `<= ₹1.00` round-off check, exact SKU + HSN/description item identity, 3-way PO/GRN matching, cumulative billing, GST/PoS/effective-date HSN checks, normalized business duplicate & 7-day possible duplicate checks | Never calls an LLM or vector database |
| **Lifecycle & Audit Service** | Enforces the 9-state machine & priority precedence, preserves extraction/correction/matching versions, enforces non-overridable Blockers vs. Price Variance overrides, writes hash-chained append-only audit rows | Never overwrites historical rule results or audit events |
| **MySQL 8 Database** | Stores masters (`users`, `roles`, `vendors`, `hsn_rates`, `purchase_orders`, `delivery_notes`), transactional invoices, evidence, versioned runs, overrides, singleton `audit_chain_state`, and hash-chained `audit_events` | Never exposes `UPDATE`/`DELETE` on `audit_events` or `INSERT`/`DELETE` on `audit_chain_state` to the runtime app DB user |
| **Future RAG Module (Stages 8–9)** | Indexes contracts, purchasing policies, invoice policies, and GST reference docs; answers reviewer questions with document/page/section citations | Never queries PO/GRN records instead of SQL; never modifies `Decimal` math, blockers, or approval status |

---

## 5. End-to-End Data Flow

```mermaid
flowchart LR
    A["1. Uploader submits PDF"] --> B["2. Validate PDF & Compute SHA-256"]
    B --> C{"Exact SHA-256 Exists?"}
    C -->|"Yes (Not Extraction Failed)"| D["Return Existing Record + Log Audit"]
    C -->|"No or Extraction Failed"| E["3. pdfplumber Text Extraction"]
    E -->|"Scanned / Encrypted / Corrupt"| F["Reject Upload with Clear Error"]
    E -->|"Text Extractable"| G["4. LLM Structured Extraction (No Tools)"]
    G -->|"Technical Failure"| H["Status: Extraction Failed"]
    G -->|"JSON Parsed"| I["5. Deterministic Quote & Label Grounding"]
    I --> J["6. SQL Retrieval (Vendor, PO, GRN, HSN, Prior Invoices)"]
    J --> K["7. Deterministic Python Rules Engine (Decimal)"]
    K --> L["8. Primary Status Routing + Save Versioned Findings"]
    L --> M["9. Reviewer Workbench (Confirm/Correct/Override/Approve/Reject)"]
    M --> N["10. Hash-Chained Audit Event"]
```

---

## 6. Invoice Upload-to-Approval Workflow

1. **Authentication:** User logs in via `POST /api/v1/auth/login`; FastAPI issues an HTTP-only session cookie and CSRF token.
2. **Upload (`Uploaded`):** `Uploader` posts a PDF. FastAPI validates PDF bytes/size, stores it in `./data/uploads/` (outside static serving), computes SHA-256, and checks `uploaded_documents`.
   - Identical SHA-256 with prior non-failed invoice → returns existing invoice + logs duplicate upload audit event.
   - Identical SHA-256 where prior invoice is `Extraction Failed` → creates new extraction attempt, preserving old attempts.
3. **Extraction (`Extracting`):** `pdfplumber` extracts text per page. Technical unreadable/scanned/password-protected PDFs are rejected clearly. Valid text goes to the LLM adapter (`Mock` or `Gemini`).
4. **Grounding & Matching:** Grounding verifier checks quotes and label proximity. SQL loads transactional records. Rules engine runs the 5-step financial check, duplicate check, GST check, and 3-way line checks.
5. **Routing (`Extraction Failed` / `Duplicate` / `Needs Review` / `Flagged` / `Matched`):** Primary status follows strict priority `1 > 2 > 3 > 4 > 5`, while **all** findings remain saved and visible.
6. **Human Review (`Approved` / `Rejected`):** A `Reviewer` (never the invoice's `Uploader`) inspects PDF evidence alongside findings, resolves any `Needs Review` fields (triggering a new versioned rule run), optionally overrides eligible `Price Variance` with evidence and reason, and approves or rejects the **entire** invoice.

---

## 7. Extraction and Evidence-Grounding Workflow

```mermaid
flowchart TD
    P["PDF Pages via pdfplumber"] --> Guard["Wrap text in untrusted-data delimiters"]
    Guard --> Adapter["LLM Provider Adapter (No Tools, Strict JSON Schema)"]
    Adapter -->|"Schema/API Error after Retries"| Fail["Extraction Failed + Log Metadata"]
    Adapter -->|"Valid Pydantic Shape"| Ground["Deterministic Grounding Verifier"]
    Ground --> Norm["Normalize whitespace, Rs/INR/₹, Indian commas, dates"]
    Norm --> QuoteCheck{"Quote found on stated page?"}
    QuoteCheck -->|"No"| FlagUncertain["Mark Field Grounding: Failed"]
    QuoteCheck -->|"Yes"| ProxCheck{"Critical field near expected label? (InvNo, GSTIN, Totals)"}
    ProxCheck -->|"No"| FlagUncertain
    ProxCheck -->|"Yes"| Pass["Mark Field Grounding: Verified"]
```

- **Key Principle:** Pydantic validates *data types and structure*, never factual truth. Only verified PDF quotes establish grounding; failed grounding on critical fields forces **`Needs Review`** and prevents approval.

---

## 8. Deterministic Matching Workflow

1. **Duplicate Check:** Normalize invoice number (`UPPER`, strip all whitespace, keep `-`, `/`, leading zeros). Match `(vendor_id, normalized_invoice_number)` for `Duplicate`; check 7-calendar-day same-vendor, different normalized invoice number, same normalized grand total including GST for `Possible Duplicate` (`Needs Review`; ambiguous date or amount also routes to `Needs Review`).
2. **GSTIN & GST Checks:** Separately validate supplier GSTIN checksum, buyer GSTIN checksum, supplier master match, place-of-supply facts (bill-to/ship-to/state), and date-effective HSN rate (`effective_from`/`effective_to`). Ambiguous tax/PoS facts route to `Needs Review`.
3. **Item Identity:** Exact SKU/item-code match preferred, confirmed with HSN + description. `RapidFuzz` suggests candidate matches only; ambiguous or low-confidence matches route to `Needs Review` (never auto-confirmed).
4. **5-Step Financial & Tolerance Sequence:**
   - Step 1: Compute line amounts (`Decimal`, `ROUND_HALF_UP`).
   - Step 2: Check line arithmetic (`<= ₹0.05` tolerance).
   - Step 3: Compute taxable amounts and GST (`ROUND_HALF_UP`).
   - Step 4: Apply at most one explicitly labelled `"Round Off"` line (`|adj| <= ₹1.00`).
   - Step 5: Compare resulting payable amount vs. extracted grand total (`<= ₹1.00` invoice-total tolerance). Round-off is never counted twice or stacked onto the total tolerance.
5. **Three-Way PO & GRN Checks:** Verify PO exists (else `Missing PO` non-overridable Blocker), GRN exists (else `Missing GRN` non-overridable Blocker), each item exists on PO (else `Item Absent from PO` non-overridable Blocker), `prev_approved_billed + current_qty <= accepted_received_qty` (else non-overridable Blocker), and unit price variance `<= max(1% of PO unit price, ₹0.50)`.

---

## 9. Human-Review Workflow

- **Needs Review Resolution:** Reviewer inspects PDF side-by-side with `PRELIMINARY / UNVERIFIED` results, confirms or corrects ungrounded fields, resolves ambiguous RapidFuzz candidates, or resolves unsupported charges / 7-day possible duplicates.
- **Correction Re-Run:** Editing a field creates a `field_corrections` record, preserves original extraction/evidence, updates active line/header values, increments `matching_runs.version_no`, and re-evaluates all rules cleanly.
- **Override Flow:** Only `PRICE_VARIANCE` is eligible for override—requires an authorized `Reviewer` (`!= Uploader`), supporting evidence text/reference, and a mandatory reason. Non-overridable Blockers (`Missing PO`, `Missing GRN`, `Item Absent from PO`, `Cumulative Qty > Received`, `Arithmetic Mismatch`, `GST Mismatch`, `Invalid GSTIN`, `Confirmed Duplicate`) cannot be overridden in UI or API.
- **Whole-Invoice Decision:** `Approve` requires status `Matched`, `is_preliminary = false`, zero un-overridden Blockers, and `reviewer_id != uploader_id`. `Reject` requires a mandatory reason.

---

## 10. Audit and Versioning Workflow

- Every extraction attempt (`extraction_attempts`), field edit (`field_corrections`), rule execution (`matching_runs` + `matching_findings`), and override (`blocker_overrides`) is **versioned and preserved**—nothing historical is overwritten.
- Every meaningful lifecycle event appends a row to `audit_events` serialized via the singleton `audit_chain_state` table (`id = 1`, pre-initialized before any audit writes). Inside one transaction, the writer locks `audit_chain_state` (`SELECT ... FOR UPDATE`), reads `current_sequence_no` and `current_head_hash`, inserts the next `audit_events` row (`sequence_no`, `actor_id`, `actor_role_snapshot`, `action`, `entity_type`, `entity_id`, `reason`, `before_json`, `after_json`, `prev_hash`, `event_hash = SHA256(prev_hash || canonical_payload)`), updates `audit_chain_state`, and commits atomically—rolling back both on any failure.
- MySQL privileges for the runtime DB user grant `INSERT`/`SELECT` only on `audit_events` (excluding `UPDATE` and `DELETE`) and `SELECT`/`UPDATE` only on `audit_chain_state` (excluding `INSERT` and `DELETE`), preserving 7-year retention alongside protected backups.
- Mutating Stage 5 workflow transactions use bounded MySQL Error `1213` deadlock retries (`backend/app/db/retry.py`: max 3 attempts with fresh `Session` instances after rollback/close, returning `503 DATABASE_DEADLOCK_RETRY_EXHAUSTED` on exhaustion), while private PDF storage normalizes Win32 extended-length (`\\?\`) path comparisons in `storage.py` after `.resolve()` traversal checks.

---

## 11. Future RAG Boundary and Integration Architecture (Stages 8–9 Only)

```mermaid
flowchart LR
    Docs["Contracts, Purchasing Policies, Invoice Policies, GST Guides"] --> Ingest["Stage 8 Offline Ingestion & Chunking"]
    Ingest --> VStore["Local Vector Store (Stage 8 Selection)"]
    Reviewer["Reviewer in Workbench (Stage 9)"] -->|"Policy Question"| RagAPI["Read-Only RAG Service"]
    RagAPI --> VStore
    RagAPI -->|"Bounded Untrusted Context + Citations"| RagLLM["LLM Citation Generator"]
    RagLLM -->|"Passages + Doc/Page Citations"| Reviewer

    SQL["MySQL 8 (PO / GRN / Invoice / HSN)"] -.->|"NO CROSSING"| RagAPI
    RagAPI -.->|"CANNOT ALTER"| Rules["Deterministic Rules / Approval Status"]
```

- **Strict Isolation Guarantees:**
  1. Stages 1–7 core matching runs with zero RAG dependencies; Stage 8 implements isolated read-only RAG (`backend/app/rag/` + local SQLite `data/rag_index/` + `/api/v1/rag/*`; detailed in `docs/rag-architecture.md` and `ADR-009`), and Stage 9 exposes the lazy-loaded Policy Assistant drawer (`PolicyAssistantWorkbench.tsx`) inside `InvoiceWorkbenchPage.tsx` strictly over `/api/v1/rag/*`.
  2. RAG never retrieves PO, GRN, or vendor master rows (SQL handles all transactional lookups).
  3. RAG never alters `Decimal` calculations, clears Blockers, or changes invoice status.
  4. Retrieved passages are treated as **untrusted reference evidence**, never executable instructions.

---

## 12. Local Execution Architecture for Windows

Because Docker is unavailable in the local environment, the system runs as three local Windows processes:
1. **Database:** `MySQL80` Windows service (`MySQL 8.0.44`) listening on `127.0.0.1:3306`.
2. **Backend:** Python 3.13 virtual environment running `uvicorn` (`FastAPI`) on `http://127.0.0.1:8000`.
3. **Frontend:** Node.js `v22.18.0` running Vite dev server (`http://localhost:5173`, proxying `/api` to `127.0.0.1:8000` or using explicit CORS + `SameSite=Lax` cookie settings) or serving the built static bundle from a local static server.

No cloud hosting, public IP binding, or remote Git repository is used.
