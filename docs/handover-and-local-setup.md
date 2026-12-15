# Final Project Handover & Windows Local Setup Guide
## AI Invoice Matching Agent with RAG — Deccan Retail Pvt Ltd (Hyderabad)

**Project Stage:** Stage 10 Final Delivery & Handover (Stages 0–10 Complete)  
**Operating Model:** Strictly local Windows deployment (no cloud hosting, no Docker requirement, offline deterministic defaults)

---

## 1. Project Overview

The **AI Invoice Matching Agent** is a locally executed, human-in-the-loop accounts-payable control system for **Deccan Retail Pvt Ltd (Hyderabad, Telangana, India)**. It automates three-way verification across:

1. **Supplier Invoice PDF** (uploaded by an `Uploader` user).
2. **Purchase Order (PO)** and line items stored in MySQL 8.
3. **Delivery Note / Goods Receipt Note (GRN)** accepted quantities stored in MySQL 8.

**Core Operating Principle:**
> *LLM extracts. SQL retrieves transactional records. RAG retrieves knowledge documents. Python decides. Humans approve.*

---

## 2. System Architecture

The application operates as three isolated local Windows processes with zero cloud hosting:

- **Database Tier (`MySQL80` on `127.0.0.1:3306`):** Stores 22 operational relational tables (`users`, `roles`, `user_sessions`, `vendors`, `hsn_rates`, `purchase_orders`, `po_lines`, `delivery_notes`, `dn_lines`, `invoices`, `uploaded_documents`, `extraction_attempts`, `extraction_field_evidence`, `invoice_lines`, `matching_runs`, `matching_findings`, `field_corrections`, `blocker_overrides`, `audit_chain_state`, `audit_events`, `system_config`, `user_roles`) plus `alembic_version`.
- **Backend API (`FastAPI` + `uvicorn` on `127.0.0.1:8000`):** Exposes `/api/v1/health`, `/api/v1/auth/*`, `/api/v1/invoices/*`, `/api/v1/audit`, and isolated read-only `/api/v1/rag/*` endpoints backed by SQLAlchemy + PyMySQL and a separate local SQLite 3 vector store (`data/rag_index/rag_store.sqlite3`).
- **Frontend UI (`React` + `Vite` dev server on `http://localhost:5173`):** Proxies `/api` to `http://127.0.0.1:8000` (same-origin cookie transport via `credentials: "include"` + in-memory `X-CSRF-Token`) and integrates a lazy-loaded Policy Assistant drawer (`PolicyAssistantWorkbench.tsx`) inside `InvoiceWorkbenchPage.tsx`.

See detailed architecture specs in [architecture.md](architecture.md), [technical-specification.md](technical-specification.md), [database-erd.md](database-erd.md), [api-contract.md](api-contract.md), [security-design.md](security-design.md), [rag-architecture.md](rag-architecture.md), and ADRs in [docs/adr/](adr/).

---

## 3. Verified Technology Stack

| Layer | Technology / Verified Local Version | Notes |
| --- | --- | --- |
| **Backend Runtime** | Python `3.13.6`, FastAPI `0.166.0`, Uvicorn `0.56.0`, Pydantic `2.14.4` | Strict schemas, typed settings (`pydantic-settings 2.16.4`) |
| **ORM & Migrations** | SQLAlchemy `2.1.10`, PyMySQL `1.2.4`, Alembic `1.20.1` | `path_separator = os`, `version_path_separator = os` |
| **Database** | MySQL Server `8.0.44` (InnoDB, `utf8mb4_unicode_ci`) | Main (`invoice_agent`) + Test (`invoice_agent_test`) |
| **PDF & Extraction** | `pdfplumber 0.11.11`, `google-genai 3.9.0` | Spawn-isolated PDF timeout & deterministic grounding |
| **RAG Storage & Embeddings** | Local SQLite 3 (WAL mode), `LocalHybridFeatureEmbedder` (`512`-dim) | Offline lexical/subword + BM25 + RRF; zero neural weight downloads |
| **Auth & Security** | `argon2-cffi 25.1.0`, `cryptography 51.0.1`, `python-multipart 0.0.34` | HTTP-only session cookies, HMAC-SHA256 CSRF, SHA-256 hash chain |
| **Frontend** | Node.js `v22.18.0`, npm `10.9.3`, React `^19.1.0`, Vite `^6.3.5`, TypeScript `^5.8.3`, Tailwind CSS `^4.1.14`, TanStack Query `^5.90.0`, `lucide-react ^0.545.0` | Code-split bundle (`324.99 kB` main + `14.63 kB` lazy RAG drawer) |
| **Testing** | `pytest 9.2.0`, `Vitest ^3.2.4`, `axe-core ^4.10.3`, `playwright-core ^1.66.0` (dev-only), Windows PowerShell `5.1` | Real Chrome automation (`chrome.exe`) + offline mocked/MySQL suites |

---

## 4. Implemented vs. Optional / Disabled / Future Features

| Category | Exact Scope |
| --- | --- |
| **Implemented & Verified** | Auth cookie sessions + CSRF + RBAC (`Uploader`, `Reviewer`, `Admin`, anti-self-approval); bounded PDF upload + active-content & scanned PDF rejection; deterministic evidence grounding; 5-step `Decimal` (`ROUND_HALF_UP`) three-way matching (`S01`–`S07`, HSN effective-date GST, duplicate/7-day near-duplicate detection, cumulative GRN lock); versioned `field_corrections`; conditionally overridable `PRICE_VARIANCE` vs non-overridable blockers; immutable append-only `audit_events` serialized by singleton `audit_chain_state`; React operational queue/upload/workbench/audit UI; isolated SQLite RAG backend + lazy Policy Assistant drawer; real Chrome E2E workflows. |
| **Optional (Enabled Explicitly)** | Live Gemini 2.5 Flash extraction (`USE_MOCK_LLM=false` + valid `GEMINI_API_KEY`) and live Gemini grounded RAG synthesis (`RAG_USE_MOCK_GENERATOR=false` + `USE_MOCK_LLM=false` + valid `GEMINI_API_KEY`). Automated fallback to offline deterministic mode is verified on blank/invalid/timed-out keys. |
| **Disabled by Default** | Live cloud LLM calls (`USE_MOCK_LLM=true`, `RAG_USE_MOCK_GENERATOR=true`), neural embedding weight downloads (`RAG_EMBEDDING_PROVIDER=local_hybrid`), and live Gemini synthesis in offline tests. |
| **Future Requirements (Not in v1)** | Admin master-data/user/config CRUD REST endpoints (`/api/v1/admin/*`, `/api/v1/masters/*`, `/api/v1/stats/dashboard`), live valid Gemini API credential benchmarking, genuine corporate policy corpus onboarding ([official-policy-onboarding.md](official-policy-onboarding.md)), structured `effective_from`/`effective_until` RAG filtering, automated MySQL scheduled backup scripts, and live GST portal GSTIN verification API integration. |

---

## 5. Financial Matching & Approval Workflow

1. **Upload & Validation:** Multipart PDF stream (`<= 15 MB`), `.pdf` + `%PDF-` magic header + active-content/bomb/page/timeout guards (`pdf_validator.py`, spawn-isolated `pdf_reader.py`), SHA-256 deduplication (`uploaded_documents`).
2. **Extraction & Evidence Grounding:** `BaseExtractor` extracts structured fields with `{value, page_number, supporting_quote, confidence}`; `grounding.py` verifies every critical field deterministically (unverified critical fields mark `is_preliminary=True` and route to `Needs Review`).
3. **Deterministic 5-Step Calculation (`Decimal`, `ROUND_HALF_UP`):**
   - Step 1: Line net/tax rounded to `0.01`.
   - Step 2: Line arithmetic verified within `₹0.05`.
   - Step 3: Invoice taxable & GST (`CGST+SGST` vs `IGST`) computed.
   - Step 4: Single explicitly labelled `Round Off` (`|adj| <= ₹1.00`).
   - Step 5: Payable compared against extracted grand total within `₹1.00` (anti-double-counting).
4. **Blocker vs. Warning Routing:**
   - Status priority: `Extraction Failed` → `Duplicate` → `Needs Review` → `Flagged` → `Matched` → `Approved` / `Rejected`.
   - Only `PRICE_VARIANCE` is conditionally overridable by a `Reviewer` (`reviewer_id != uploaded_by`) with reason + evidence note; `MISSING_PO`, `MISSING_GRN`, `INVALID_GSTIN`, `GST_MISMATCH`, `ARITHMETIC_MISMATCH`, `CONFIRMED_DUPLICATE`, `CUMULATIVE_QTY_EXCEEDED`, `ITEM_ABSENT_FROM_PO`, and `INVALID_FINANCIAL_VALUE` are non-overridable.
   - Approval acquires `SELECT ... FOR UPDATE` on `purchase_orders` and `po_lines`, re-checking `SUM(approved billed qty) + current_qty <= accepted_received_qty`.

---

## 6. Authentication, Authorization & Security Controls

- **Passwords:** `Argon2id` (`argon2-cffi`).
- **Sessions & CSRF:** CSPRNG opaque session cookie (`HttpOnly`, `SameSite=Lax`, hashed in `user_sessions`) paired with `X-CSRF-Token` validated on all mutating routes (`zero` `localStorage`/`sessionStorage`/`document.cookie` reads).
- **RBAC:** `Uploader` (own uploads + `Extraction Failed` retry), `Reviewer` (all non-own invoices: corrections, `PRICE_VARIANCE` overrides, approve/reject, reprocess), `Admin` (read-only invoice & global `/audit` oversight + RAG admin ingestion API). Dual-role self-approval raises `403 SELF_APPROVAL_FORBIDDEN`.
- **Audit Integrity:** Runtime MySQL account `invoice_app_user` holds `SELECT, INSERT` only on `audit_events`, `SELECT, UPDATE` only on `audit_chain_state`, and `zero` privileges on `alembic_version`. Every audit event locks singleton `audit_chain_state(id=1)` via `SELECT ... FOR UPDATE` and chains SHA-256 `prev_hash -> event_hash`.

---

## 7. Database & RAG Design Summary

- **Relational Schema (`invoice_agent` / `invoice_agent_test`):** 22 application tables created by Alembic migrations `0001_initial_schema` and `0002_seed_core_defaults` (`Roles` + 7 `system_config` tolerances). `DECIMAL(14,2)` currency, `DECIMAL(14,4)` quantities/unit prices, `DECIMAL(5,2)` GST rates, and generated `UNIQUE(canonical_registry_key)` preventing concurrent business-key duplicates.
- **RAG Storage & Grounding (`backend/app/rag/`):** Completely isolated from MySQL matching/lifecycle (`read_only_guarantee=True`). RBAC and `is_current` SQL pre-filtering precedes hybrid scoring (`0.45 * cosine + 0.35 * BM25(k1=1.2, b=0.5) + 0.20 * RRF(k=30)`), injection neutralization (`[UNTRUSTED_DIRECTIVE_NEUTRALIZED]`), verbatim citation pruning, and persistent UI disclaimer (`POLICY_DISCLAIMER_TEXT`) + synthetic badges (`SYNTHETIC_SOURCE_LABEL`).

---

## 8. Windows Local Setup & Installation Instructions

### 8.1 Prerequisites
- **OS:** Windows 10/11 with Windows PowerShell `5.1` (`powershell.exe`)
- **Python:** `3.13.6` (3.11+ supported) on `PATH`
- **Node.js & npm:** Node `v22.18.0`, npm `10.9.3`
- **MySQL Server:** Local `MySQL80` Windows service (`MySQL 8.0.44`) listening on `127.0.0.1:3306`
- **MySQL Workbench (optional GUI inspection):** Connect to `127.0.0.1:3306` to inspect `invoice_agent` tables cleanly
- **Google Chrome (for Playwright E2E):** `C:\Program Files\Google\Chrome\Application\chrome.exe`

### 8.2 Virtual Environment & Dependencies

```powershell
# From C:\Ai financial invoice agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

Set-Location frontend
npm install
Set-Location ..
```

*(Note: `npm install` installs `playwright-core` into `devDependencies` without downloading Playwright browser binaries because `frontend/` uses `playwright-core` against local Chrome.)*

### 8.3 Database Initialization & Least-Privilege Setup

```powershell
# 1. Start MySQL80 Windows service if stopped (requires admin PowerShell if stopped)
Get-Service MySQL80

# 2. Fresh interactive bootstrap (prompts cleanly for MySQL root password once,
#    writes CSPRNG credentials to gitignored .env, runs Alembic migrations on both DBs,
#    and applies least-privilege runtime grants via scripts/apply_app_grants.py):
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_local_mysql.ps1

# If resuming after an interrupted setup without overwriting .env:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_local_mysql.ps1 -Resume
```

### 8.4 Migration Verification Commands

```powershell
Set-Location backend
$env:ALEMBIC_DATABASE_NAME = "invoice_agent"
..\.venv\Scripts\alembic.exe current
$env:ALEMBIC_DATABASE_NAME = "invoice_agent_test"
..\.venv\Scripts\alembic.exe current
Remove-Item Env:ALEMBIC_DATABASE_NAME
Set-Location ..
```

Expected head on both databases: `0002_seed_core_defaults (head)` with zero warnings.

### 8.5 Local Startup (Development)

Open two terminals in `C:\Ai financial invoice agent`:

**Terminal 1 — FastAPI Backend (`127.0.0.1:8000`):**
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:get_default_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```
Verify backend health in browser or PowerShell:
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

**Terminal 2 — React + Vite Frontend (`http://localhost:5173`):**
```powershell
Set-Location frontend
npm run dev
```
Open `http://localhost:5173` in Chrome/Edge. For a production static bundle build, run `npm run build` inside `frontend/`.

### 8.6 Required Environment Variables (`.env` Template in `.env.example`)
- `DB_HOST`, `DB_PORT`, `DB_NAME=invoice_agent`, `DB_TEST_NAME=invoice_agent_test`, `DB_APP_USER=invoice_app_user`, `DB_APP_PASSWORD`, `DB_MIGRATION_USER=invoice_migrator`, `DB_MIGRATION_PASSWORD`
- `CSRF_SECRET` (non-placeholder random secret required before login)
- `USE_MOCK_LLM=true`, `RAG_USE_MOCK_GENERATOR=true` (keep `true` for offline/deterministic mode)
- `GEMINI_API_KEY` (required only if disabling mock flags intentionally)
- `UPLOAD_STORAGE_DIR=./data/uploads`, `RAG_INDEX_DIR=./data/rag_index`, `RAG_STORAGE_DIR=./data/rag_index/docs`, `BACKUP_STORAGE_DIR=./data/backups`

---

## 9. Verification & Testing Commands

```powershell
# Backend unit + extraction suites (offline)
.\.venv\Scripts\python.exe -m pytest tests\unit tests\extraction -q

# Backend RAG tests (uses invoice_agent_test + temp SQLite)
.\.venv\Scripts\python.exe -m pytest tests\rag -v

# Backend MySQL 8 integration suite (uses invoice_agent_test)
.\.venv\Scripts\python.exe -m pytest tests\integration -q

# Windows PowerShell 5.1 setup script tests
powershell -NoProfile -ExecutionPolicy Bypass -File tests\powershell\test_setup_local_mysql.ps1

# Frontend static types, unit/accessibility suite, and bundle build
Set-Location frontend
npm run typecheck
npm run test
npm run build
Set-Location ..
```

---

## 10. Troubleshooting Guide

| Symptom / Error | Likely Cause & Verified Fix |
| --- | --- |
| `Can't connect to MySQL server on '127.0.0.1'` / HTTP `503` on `/api/v1/health` | `MySQL80` Windows service is stopped or wrong `DB_PORT`/`DB_APP_PASSWORD` in `.env`. Start `MySQL80` and verify credentials (`setup_local_mysql.ps1 -Resume`). |
| Port `8000` or `5173` already in use | Stale local `uvicorn` or `vite` process running. Stop the existing PID (`Get-NetTCPConnection -LocalPort 8000,5173`) before restarting. |
| `RuntimeError: CSRF_SECRET must be configured with a non-placeholder secret` | `.env` missing or still has `CHANGE_ME_...`. Populate a CSPRNG `CSRF_SECRET` or re-run `setup_local_mysql.ps1`. |
| `401 UNAUTHENTICATED` on `/api/*` | Session cookie missing/expired, or frontend accessed on `127.0.0.1:5173` instead of `http://localhost:5173` (`FRONTEND_ORIGIN` / Vite `/api` proxy expects `localhost:5173` for cookie alignment). |
| `403 CSRF_INVALID` on `POST` routes | Mutating request missing `X-CSRF-Token` header returned by `/auth/login` or `/auth/me`. Ensure calls go through `apiClient` and same-origin `/api` proxy. |
| `422 UNSUPPORTED_PDF` on upload | File exceeds `15 MB`, lacks `.pdf` extension / `%PDF-` signature, is password-encrypted, scanned/image-only without text layer, or contains `/JavaScript`/`/OpenAction`/`/Launch`/`/EmbeddedFiles`. |
| Gemini `400 API_KEY_INVALID` / `TIMEOUT` | Mock flags set to `false` with missing, expired, or invalid `GEMINI_API_KEY`. Extraction records `Extraction Failed` with redacted message; RAG safely falls back to `deterministic_grounded_offline`. Keep `USE_MOCK_LLM=true` and `RAG_USE_MOCK_GENERATOR=true` for offline mode. |
| RAG index returns 0 documents or stale index | Local SQLite store at `data/rag_index/rag_store.sqlite3` starts empty on a fresh workspace; an `Admin` user must ingest knowledge docs via `POST /api/v1/rag/documents/ingest` (see [official-policy-onboarding.md](official-policy-onboarding.md)). |
| Vite `/api` proxy `ECONNREFUSED` | FastAPI backend (`uvicorn` on `127.0.0.1:8000`) is not running or was started without `--factory` (`app.main:get_default_app --factory`). |

---

## 11. Known Limitations & Governance Boundaries

1. **Offline Lightweight RAG Embeddings:** Uses zero-download `LocalHybridFeatureEmbedder` (`local_hybrid_feature_512_v1`) rather than neural semantic embeddings (`ADR-009`); unseen out-of-scope queries containing frequent header terms (`Deccan`, `Hyderabad`, `days`) can trigger partial lexical matches (`6/8` unseen stress benchmark).
2. **Live Gemini Key Not Exercised Validly:** Local `.env` `GEMINI_API_KEY` failed external auth (`400 API_KEY_INVALID`), so live Gemini extraction/RAG quality awaits a valid enterprise credential; all offline mock paths and automatic RAG fallback paths are verified.
3. **Synthetic RAG Corpus:** Only synthetic test fixtures exist (`tests/fixtures/rag_corpus/`) until Deccan Retail provides official signed-off corporate SOPs and contracts ([official-policy-onboarding.md](official-policy-onboarding.md)).
4. **Vitest Transitive Dev Advisories:** `npm audit --omit=dev` has `0` runtime vulnerabilities; dev-only `vitest ^3.2.4` carries upstream transitive advisories in `@vitest/mocker` / `tinypool` (requires breaking upgrade to `vitest@5.1.2`, isolated from production builds).
5. **Client vs. Server RAG Cancellation:** Browser `AbortController` cancels UI fetches cleanly, while backend `/api/v1/rag/query` executes as a bounded read-only synchronous thread (`<= 3000 ms`).

---

## 12. Stages 0–10 Delivery Status Table

| Stage | Name | Status | Verification Evidence |
| --- | --- | --- | --- |
| **Stage 0** | Requirements Finalization & Source Discovery | **CLOSED** | Approved baseline, untouched brief & ZIP preserved |
| **Stage 1** | Architecture, Technical Spec & Monorepo Setup | **CLOSED** | Architecture, ERD, API contract, Security, ADRs `001–008` |
| **Stage 2** | MySQL 8 Foundation, Migrations, Decimal & Auth/RBAC | **CLOSED** | Alembic `0001–0002`, least-privilege grants, PowerShell & DB tests |
| **Stage 3** | Deterministic Three-Way Matching Engine | **CLOSED** | `Decimal` 5-step calculator, GST, item identity, duplicate & `S01–S07` tests |
| **Stage 4** | PDF Validation, Extraction Adapter & Evidence Grounding | **CLOSED** | Spawn PDF timeout, mock/Gemini adapter bounds, label-proximity tests |
| **Stage 5** | FastAPI Invoice Lifecycle API & Concurrency Controls | **CLOSED** | Streaming upload, deadlock retry, savepoint duplicate race, override/approve locks |
| **Stage 6** | React Operational Frontend (`6B.1–6B.5`) | **CLOSED** | Design system, cookie/CSRF shell, queue, upload, workbench, admin audit, `axe` |
| **Stage 7** | Core Integration & Synthetic Dataset Evaluation | **CLOSED** | Multi-suite integration + Alembic logging capture fix verified |
| **Stage 8** | Isolated Local SQLite RAG Module & Evaluation | **CLOSED** | Chunking, RBAC SQL filtering, hybrid retrieval, citation pruning, `ADR-009` |
| **Stage 9** | Policy Assistant Workbench Drawer Integration | **CLOSED** | Lazy drawer trigger, disclaimers, synthetic badges, Rollup chunk split (`324.99 kB`) |
| **Stage 9.5** | Stage 9 Limitations Remediation & Re-Verification | **CLOSED** | Lightweight retrieval tuning (`MRR 1.0`, `Precision@5 0.8911`), Alembic warning fixed, real Chrome E2E |
| **Stage 10** | Final Project Verification, Handover & Documentation | **CLOSED** | Full repo/secret/dep audit, complete Chrome E2E business workflow, final regression suites |
