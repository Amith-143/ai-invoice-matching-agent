# ADR-008: Versioned Corrections and Append-Only Hash-Chained Audit History

- **Status:** Approved (Stage 0/1)
- **Context:** Financial auditing requires preserving what the AI originally extracted, what preliminary rules ran, what a Reviewer changed or overrode, and why an invoice was approved or rejected—retained for 7 years. Overwriting fields or rule rows destroys accountability.
- **Decision:** Preserve all `extraction_attempts`, `extraction_field_evidence`, `field_corrections`, `matching_runs` (`version_no` incremented), `matching_findings`, and `blocker_overrides` as immutable versioned records. Record every meaningful event in `audit_events` with sequential `event_hash = SHA256(prev_hash || canonical_payload)`, serialized across concurrent transactions (including empty-table startup) via a pre-initialized singleton `audit_chain_state` row (`id = 1`, `CHECK (id = 1)`) locked with `SELECT ... FOR UPDATE` and updated atomically inside the same transaction. Grant the runtime MySQL user `INSERT`/`SELECT` only on `audit_events` (revoking `UPDATE`/`DELETE`) and `SELECT`/`UPDATE` only on `audit_chain_state` (revoking `INSERT`/`DELETE`), with 7-year retention and protected local backups.
- **Alternatives Considered:**
  1. *In-place `UPDATE` on `invoices` and `mismatches`:* Destroys prior AI evidence and pre-correction rule outputs.
  2. *Plain `audit_log` without hash chaining:* Meets basic logging but lacks tamper-detection evidence across rows.
- **Consequences:** Slightly more schema structure, but guarantees full historical replayability and tamper detection (explicitly documented as *tamper-evident*, not claiming absolute immunity against privileged OS/DBA attacks).
