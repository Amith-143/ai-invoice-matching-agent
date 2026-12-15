# AI Invoice Matching Agent with RAG — Deccan Retail Pvt Ltd

Local-only three-way invoice matching application for **Deccan Retail Pvt Ltd (Hyderabad, Telangana, India)**.

> **Core Principle:** LLM extracts. SQL retrieves transactional records. RAG retrieves knowledge documents. Python decides. Humans approve.

## Project Status

- **Stages 0–1 (Requirements, Architecture & Project Setup):** Complete.
- **Stage 2 (MySQL 8 Foundation, Migrations, Decimal Precision & Auth/RBAC):** Complete.
- **Stage 3 (Deterministic Three-Way Matching Engine):** Complete.
- **Stage 4 (PDF Validation, Gemini/Mock Extraction & Evidence Grounding):** Complete.
- **Stage 5 (FastAPI Invoice Lifecycle API & Concurrency Controls):** Complete.
- **Stage 6 (React + Vite + TypeScript Operational Frontend):** Complete (`frontend/`).
- **Stage 7 (Core Integration & Evaluation Suite):** Complete.
- **Stage 8 (Isolated Local SQLite RAG Module & Evaluation):** Complete (`backend/app/rag/`).
- **Stage 9 / 9.5 (Policy Assistant Workbench Drawer, Remediation & Real Chrome E2E Verification):** Complete (official corporate policy onboarding documented in `docs/official-policy-onboarding.md`).
- **Stage 10 (Final Delivery, Verification & Handover):** Complete — see [docs/handover-and-local-setup.md](docs/handover-and-local-setup.md).

## Local Setup & Running Locally (Windows)

1. **MySQL 8 Database (`MySQL80` on `127.0.0.1:3306`):** Initialize `invoice_agent` and `invoice_agent_test`, run Alembic migrations as `invoice_migrator`, and apply least-privilege runtime grants (`scripts/README.md`). Never store root credentials in `.env`.
2. **Backend (FastAPI + Python `.venv`):**
   - Default offline/deterministic flags in `.env`: `USE_MOCK_LLM=True`, `RAG_USE_MOCK_GENERATOR=True` (grounded extractive mode; live Gemini remains disabled unless explicitly enabled).
   - Policy Assistant retrieval uses `LocalHybridFeatureEmbedder` (`local_hybrid_feature_512_v1`), a zero-download keyword/subword embedder rather than neural semantic embeddings.
   - Start backend: `.venv\Scripts\python.exe -m uvicorn app.main:get_default_app --factory --app-dir backend --host 127.0.0.1 --port 8000`
3. **Frontend (React + Vite on `http://localhost:5173`):**
   - Install/verify inside `frontend/` (`npm run typecheck`, `npm run test`, `npm run build`).
   - Start dev server with `/api` proxy to `127.0.0.1:8000`: `cd frontend; npm run dev`
4. **Automated Verification Suites:**
   - Backend unit + extraction: `.venv\Scripts\python.exe -m pytest tests\unit tests\extraction -q`
   - Backend RAG: `.venv\Scripts\python.exe -m pytest tests\rag -v`
   - Backend MySQL integration (`invoice_agent_test`): `.venv\Scripts\python.exe -m pytest tests\integration -q`
   - PowerShell setup checks: `powershell -NoProfile -ExecutionPolicy Bypass -File tests\powershell\test_setup_local_mysql.ps1`
   - Frontend checks (`frontend/`): `npm run typecheck`, `npm run test`, `npm run build`

See [docs/handover-and-local-setup.md](docs/handover-and-local-setup.md) for prerequisites, troubleshooting, feature boundaries, and complete Stage 0–10 handover details.

## Repository Layout

- `docs/` — System architecture, technical specification, database ERD, API contract, security design, RAG architecture, official policy onboarding, handover/setup guide, and ADRs (`docs/adr/`).
- `backend/` — FastAPI backend, SQLAlchemy ORM models, Alembic migrations, `Decimal` deterministic matching engine, PDF/LLM extraction & grounding, invoice lifecycle services, and isolated SQLite RAG module.
- `frontend/` — React 19 + Vite + TypeScript operational workbench, Role-based shell, and lazy-loaded Policy Assistant drawer.
- `tests/` — `pytest` unit, extraction, RAG, MySQL 8 integration suites, PowerShell setup tests, plus Vitest + Chrome Playwright suites under `frontend/tests/`.
- `data/` — Local storage documentation separating untouched source assets from gitignored runtime uploads, backups, and SQLite RAG index storage.
- `scripts/` — Windows local MySQL bootstrap (`setup_local_mysql.ps1`), SQL initialization, recovery helper, and least-privilege grants enforcement (`apply_app_grants.py`).

## Untouched Source Materials

The original project materials placed in this workspace remain unmodified:
- `AI Invoice Matching Agent  Project Brief.pdf`
- `invoice_agent_test_data.zip`
