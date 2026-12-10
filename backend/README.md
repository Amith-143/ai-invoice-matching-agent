# Backend Placeholder (Stage 2–5 & 8–9)

This directory will house the Python 3.13+ FastAPI backend, organized into:
- Core configuration, session/CSRF security, and RBAC dependencies (`Uploader`, `Reviewer`, `Admin`).
- SQLAlchemy ORM models, MySQL 8 migrations, and `Decimal` financial helpers.
- Pure-Python deterministic three-way matching engine (zero LLM calls).
- PDF validation (`pdfplumber`), swappable LLM extraction adapter (`Gemini` + `Mock`), prompt-injection defenses, and quote/label grounding verifier.
- Workflow lifecycle orchestrator, versioned corrections, eligible Price Variance overrides, and hash-chained audit logging.
- Isolated RAG module (Stages 8–9 only, post-core acceptance).

No application code or packages are installed in Stage 1. See `../docs/technical-specification.md` and `../docs/stage-1-implementation-plan.md`.
