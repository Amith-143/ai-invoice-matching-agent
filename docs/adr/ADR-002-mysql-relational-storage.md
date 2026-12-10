# ADR-002: MySQL 8 Relational Storage with SQLAlchemy and PyMySQL

- **Status:** Approved (Stage 0/1)
- **Context:** Invoice three-way matching relies on strongly structured master and transactional records (vendors, effective-dated HSN rates, POs, PO lines, GRNs, invoices, findings, and audit history) plus atomic uniqueness guarantees and exact `DECIMAL` arithmetic. Docker is unavailable locally, while MySQL 8.0.44 is installed on Windows.
- **Decision:** Use **local MySQL 8** via **SQLAlchemy** and **PyMySQL** with explicit `DECIMAL` columns, foreign keys, and a MySQL 8 generated `UNIQUE` column (`canonical_registry_key`) for race-safe confirmed duplicate prevention.
- **Alternatives Considered:**
  1. *SQLite:* Zero setup, but lacks concurrent write locking, native `ENUM`/generated column parity, and multi-user privilege separation (`REVOKE UPDATE, DELETE` on `audit_events`).
  2. *PostgreSQL:* Strong alternative, but the project brief, `seed.sql`, and local environment already center on MySQL 8.0.44.
- **Consequences:** Requires verifying local `MySQL80` service credentials/roles in Stage 2, while giving production-grade relational integrity, `DECIMAL` accuracy, and SQL-level append-only audit controls.
