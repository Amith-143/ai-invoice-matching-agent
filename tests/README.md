# Automated Test Suites (Stages 2–10)

Implemented verification suites across backend, database, setup scripts, and frontend:
- `tests/unit/` — Pure-Python `Decimal` (`ROUND_HALF_UP`) math, GSTIN checksums, invoice normalization, 5-step round-off verification, state machine, deadlock retry, DDL, and setup script checks.
- `tests/extraction/` — Offline extraction & grounding tests using `MockFixtureExtractor`, real dataset PDFs, prompt-injection tests, and spawn-isolated PDF validation guards.
- `tests/integration/` — Real MySQL 8 (`invoice_agent_test`) integration tests for HTTP-only cookies, CSRF, RBAC, anti-self-approval, SHA-256 & business-key duplicate races, deadlock recovery, Alembic migration round-trip, and hash-chained audit verification.
- `tests/rag/` — Isolated SQLite RAG ingestion, hybrid retrieval benchmark gates, prompt-injection sanitization, Gemini fallback/safety tests, and MySQL-backed API RBAC tests.
- `tests/powershell/` — Windows PowerShell 5.1 setup & CSPRNG helper tests.
- `frontend/tests/` — Vitest + React Testing Library + `axe-core` UI/accessibility/cancellation tests, complemented by real Chrome `playwright-core` E2E verification.

See [../docs/handover-and-local-setup.md](../docs/handover-and-local-setup.md), [../docs/technical-specification.md](../docs/technical-specification.md), and [../docs/security-design.md](../docs/security-design.md).
