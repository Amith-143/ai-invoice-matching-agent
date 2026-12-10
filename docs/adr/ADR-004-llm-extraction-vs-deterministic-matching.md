# ADR-004: Swappable LLM Extraction vs. Deterministic Python Rules Engine

- **Status:** Approved (Stage 0/1)
- **Context:** Supplier invoices vary in layout (Style A, Style B, wrapped descriptions), making fixed regex brittle. However, LLMs are non-deterministic, can hallucinate numbers, and are susceptible to prompt injection embedded inside untrusted PDFs.
- **Decision:** Separate responsibilities strictly: **Gemini** (behind a swappable `BaseExtractor` interface with `MockFixtureExtractor` for offline tests) performs structured extraction *with zero tools*, returning page numbers and supporting quotes; deterministic Python code verifies grounding against `pdfplumber` text and runs all matching, duplicate, GST, and tolerance decisions.
- **Alternatives Considered:**
  1. *End-to-end LLM agent with DB tools:* Unacceptable financial, hallucination, and prompt-injection risk.
  2. *Pure regex/template parser:* Breaks easily on layout variations.
- **Consequences:** Extraction accuracy and decision accuracy can be measured independently, tests run deterministically offline without API calls, and no LLM output can trigger approval without verification and human sign-off.
