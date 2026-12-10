# Tests Placeholder (Stage 2–10)

This directory will house automated test suites using `pytest` (and lightweight frontend verification in Stage 6):
- Unit tests for `Decimal` (`ROUND_HALF_UP`) math, GSTIN checksums, invoice-number normalization, 5-step round-off sequence (anti-double-counting), and deterministic matching rules (`S01`–`S07` plus expanded scenarios).
- Offline extraction & grounding tests using recorded JSON fixtures, mock LLM responses, negative PDF fixtures, and prompt-injection tests.
- API integration & security tests for cookie sessions, CSRF, RBAC (`Admin` visibility vs. `Reviewer` rights, self-approval block), SHA-256 deduplication, state transitions, and hash-chained audit verification.
- Stage 7 ~100-invoice train/dev/held-out evaluation harness.
- Stage 8–9 independent RAG retrieval & citation faithfulness tests.

See `../docs/technical-specification.md` (§9) and `../docs/security-design.md`.
