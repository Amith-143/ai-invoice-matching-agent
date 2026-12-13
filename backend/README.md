# Backend Application (Stages 2–5 Complete; Stages 6 & 8–9 Pending)

Python 3.13.6 FastAPI backend organized into:
- **Core & Auth (`app/core/`, `app/auth/`):** Pydantic settings, `Decimal` utilities, Argon2id password hashing, SHA-256 hashed server cookie sessions, CSRF protection, redacted JSON logging, and RBAC dependencies (`Uploader`, `Reviewer`, `Admin`).
- **Database (`app/db/`):** 22-table MySQL 8.0.44 schema via Alembic (`0001_initial_schema.py`, `0002_seed_core_defaults.py`), SQLAlchemy ORM models, and repositories.
- **Matching (`app/matching/`):** Pure-Python deterministic three-way matching engine (`Decimal`, `ROUND_HALF_UP`, zero LLM calls).
- **Extraction (`app/extraction/`):** Bounded spawn-isolated PDF validation (`pdfplumber`), structural active-content/bomb inspection, swappable LLM adapter (`GeminiFlashExtractor` + `MockFixtureExtractor`), and deterministic quote/entity grounding verifier.
- **Lifecycle & API (`app/lifecycle/`, `app/api/v1/`):** Private PDF storage (`./data/uploads/<yyyy>/<mm>/<sha256>.pdf`), 9-state transition guard, bounded synchronous orchestration, versioned field corrections, `PRICE_VARIANCE`-only blocker overrides, hierarchical lock approval/rejection, and hash-chained `audit_events`.

## Dependencies & Local Testing

`backend/requirements.txt` includes `python-multipart>=0.0.20,<1.0.0` (verified installed `0.0.34`) required for FastAPI `multipart/form-data` invoice uploads.

Run test suites sequentially (never run PDF extraction and MySQL integration tests simultaneously):
1. `.\.venv\Scripts\python.exe -m pytest tests\unit -v`
2. `.\.venv\Scripts\python.exe -m pytest tests\extraction -v`
3. `.\.venv\Scripts\python.exe -m pytest tests\integration -v`
4. `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\tests\powershell\test_setup_local_mysql.ps1"`
