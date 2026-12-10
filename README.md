# AI Invoice Matching Agent with RAG — Deccan Retail Pvt Ltd

Local-only three-way invoice matching application for **Deccan Retail Pvt Ltd (Hyderabad, Telangana, India)**.

> **Core Principle:** LLM extracts. SQL retrieves transactional records. RAG retrieves knowledge documents. Python decides. Humans approve.

## Project Status

- **Stage 0 (Requirements & Readiness Audit):** Complete.
- **Stage 1 (Architecture, Technical Specification & Project Setup):** Documentation & local monorepo skeleton.
- **Implementation (Stages 2–10):** Not started (requires explicit stage-by-stage authorization).

## Repository Layout

- `docs/` — System architecture, technical specification, database ERD, API contract, security design, Stage 1 implementation plan, and ADRs (`docs/adr/`).
- `backend/` — Future FastAPI backend, SQLAlchemy models, `Decimal` deterministic matching engine, PDF/LLM extraction & grounding, and (Stages 8–9) RAG module.
- `frontend/` — Future React + Vite + TypeScript operational workbench.
- `tests/` — Future `pytest` unit, integration, security, and evaluation suites.
- `data/` — Documentation for separating untouched original test assets from runtime uploads, evaluation data, backups, and future RAG knowledge documents.
- `scripts/` — Future local database, seed import, backup/restore, and evaluation helper scripts.

## Untouched Source Materials

The original project materials placed in this workspace remain unmodified:
- `AI Invoice Matching Agent  Project Brief.pdf`
- `invoice_agent_test_data.zip`
