# Database Entity-Relationship Diagram (MySQL 8)

**Stage:** Stages 2–10 Implemented (MySQL `8.0.44` schema managed via Alembic `0002_seed_core_defaults`)  
**Target Engine:** MySQL 8.0.44 (InnoDB, `utf8mb4_unicode_ci`)

---

## 1. Mermaid ER Diagram

```mermaid
erDiagram
    users ||--o{ user_roles : "assigned"
    roles ||--o{ user_roles : "granted_to"
    users ||--o{ user_sessions : "owns"
    users ||--o{ system_config : "updates"

    vendors ||--o{ purchase_orders : "receives"
    purchase_orders ||--o{ po_lines : "contains"
    purchase_orders ||--o{ delivery_notes : "fulfilled_by"
    delivery_notes ||--o{ dn_lines : "records"
    po_lines ||--o{ dn_lines : "receives_against"

    users ||--o{ uploaded_documents : "uploads"
    uploaded_documents ||--o{ invoices : "backs"
    users ||--o{ invoices : "uploads_or_decides"
    vendors ||--o{ invoices : "bills"
    purchase_orders ||--o{ invoices : "referenced_by"

    invoices ||--o{ extraction_attempts : "has"
    extraction_attempts ||--o{ extraction_field_evidence : "produces"
    extraction_attempts ||--o{ invoice_lines : "extracts"
    invoices ||--o{ invoice_lines : "contains"
    po_lines ||--o{ invoice_lines : "matched_to"

    invoices ||--o{ matching_runs : "evaluated_by"
    extraction_attempts ||--o{ matching_runs : "inputs"
    matching_runs ||--o{ matching_findings : "emits"
    invoice_lines ||--o{ matching_findings : "relates_to"

    invoices ||--o{ field_corrections : "tracks"
    invoices ||--o{ blocker_overrides : "records"
    matching_findings ||--o{ blocker_overrides : "overridden_by"
    users ||--o{ blocker_overrides : "authorizes"
    users ||--o{ field_corrections : "edits"

    invoices ||--o{ audit_events : "logged_in"
    users ||--o{ audit_events : "triggers"
    audit_chain_state ||--o{ audit_events : "serializes"

    users {
        BIGINT id PK
        VARCHAR username UK
        VARCHAR email UK
        VARCHAR password_hash
        BOOLEAN is_active
    }
    roles {
        INT id PK
        ENUM name UK
    }
    user_roles {
        BIGINT user_id PK,FK
        INT role_id PK,FK
        BIGINT assigned_by FK
    }
    user_sessions {
        CHAR id PK
        BIGINT user_id FK
        CHAR csrf_token_hash
        DATETIME expires_at
        DATETIME revoked_at
    }
    system_config {
        VARCHAR config_key PK
        VARCHAR config_value
        ENUM value_type
        BIGINT updated_by FK
    }
    vendors {
        INT id PK
        VARCHAR name
        CHAR gstin UK
        VARCHAR state_name
        CHAR state_code
    }
    hsn_rates {
        INT id PK
        VARCHAR hsn_code
        DECIMAL gst_rate
        DATE effective_from
        DATE effective_to
    }
    purchase_orders {
        INT id PK
        VARCHAR po_number UK
        INT vendor_id FK
        DATE po_date
        DECIMAL total_before_gst
        CHAR bill_to_state_code
        CHAR ship_to_state_code
    }
    po_lines {
        INT id PK
        INT po_id FK
        INT line_no
        VARCHAR item_code
        VARCHAR item_name
        VARCHAR hsn_code
        DECIMAL qty_ordered
        DECIMAL unit_price
        DECIMAL gst_rate
    }
    delivery_notes {
        INT id PK
        INT po_id FK
        VARCHAR dn_number UK
        DATE received_date
    }
    dn_lines {
        INT id PK
        INT dn_id FK
        INT po_line_id FK
        VARCHAR item_code
        VARCHAR item_name
        DECIMAL qty_received
        DECIMAL qty_accepted
    }
    uploaded_documents {
        BIGINT id PK
        CHAR file_sha256 UK
        VARCHAR original_filename
        VARCHAR storage_path UK
        BIGINT uploaded_by FK
    }
    invoices {
        BIGINT id PK
        BIGINT document_id FK
        BIGINT uploaded_by FK
        INT vendor_id FK
        INT po_id FK
        VARCHAR invoice_number_raw
        VARCHAR normalized_invoice_number
        VARCHAR canonical_registry_key UK
        DATE invoice_date
        DECIMAL taxable_value
        DECIMAL cgst_amount
        DECIMAL sgst_amount
        DECIMAL igst_amount
        DECIMAL round_off_amount
        DECIMAL grand_total
        ENUM status
        BOOLEAN is_preliminary
    }
    invoice_lines {
        BIGINT id PK
        BIGINT invoice_id FK
        BIGINT extraction_attempt_id FK
        INT version_no
        INT line_no
        ENUM line_type
        VARCHAR item_code
        VARCHAR item_name
        VARCHAR hsn_code
        DECIMAL qty
        DECIMAL unit_price
        DECIMAL gst_rate
        DECIMAL taxable_amount
        DECIMAL tax_amount
        DECIMAL line_total
        INT matched_po_line_id FK
        BOOLEAN is_human_corrected
        BOOLEAN is_active
    }
    extraction_attempts {
        BIGINT id PK
        BIGINT invoice_id FK
        INT attempt_no
        VARCHAR provider
        VARCHAR model_name
        VARCHAR prompt_version
        ENUM status
        INT retry_count
        JSON raw_response_json
    }
    extraction_field_evidence {
        BIGINT id PK
        BIGINT extraction_attempt_id FK
        BIGINT invoice_id FK
        VARCHAR field_path
        TEXT extracted_value
        INT page_number
        TEXT supporting_quote
        ENUM grounding_status
        BOOLEAN label_proximity_passed
        BOOLEAN is_human_corrected
    }
    matching_runs {
        BIGINT id PK
        BIGINT invoice_id FK
        INT version_no
        BIGINT extraction_attempt_id FK
        BIGINT triggered_by FK
        ENUM trigger_type
        BOOLEAN is_preliminary
        ENUM resulting_status
        JSON config_snapshot_json
    }
    matching_findings {
        BIGINT id PK
        BIGINT matching_run_id FK
        BIGINT invoice_id FK
        BIGINT invoice_line_id FK
        VARCHAR finding_code
        ENUM severity
        BOOLEAN is_overridable
        DECIMAL amount_impact
        TEXT explanation
    }
    field_corrections {
        BIGINT id PK
        BIGINT invoice_id FK
        VARCHAR field_path
        TEXT previous_value
        TEXT new_value
        BIGINT corrected_by FK
    }
    blocker_overrides {
        BIGINT id PK
        BIGINT invoice_id FK
        BIGINT matching_finding_id FK
        BIGINT reviewer_id FK
        ENUM original_severity
        TEXT reason
        TEXT evidence_note
    }
    audit_chain_state {
        TINYINT id PK
        BIGINT current_sequence_no
        CHAR current_head_hash
        DATETIME updated_at
    }
    audit_events {
        BIGINT id PK
        BIGINT sequence_no UK
        BIGINT invoice_id FK
        BIGINT actor_id FK
        VARCHAR action
        CHAR prev_hash
        CHAR event_hash UK
    }
```

---

## 2. Consistency Notes Between Diagram and Specification

1. **All 22 entities** match the table inventory in `docs/technical-specification.md` (§3).
2. **`hsn_rates` effective-date model:** Uses surrogate `id` PK + `UNIQUE (hsn_code, effective_from)` instead of `hsn_code` as sole PK, allowing historical and future tax-rate windows while importing the 7 supplied `seed.sql` rates intact. Non-overlapping `[effective_from, effective_to]` ranges per `hsn_code` are enforced in service transactions alongside `CHECK (effective_to IS NULL OR effective_to >= effective_from)`.
3. **Race-safe confirmed duplicate guard:** `invoices.canonical_registry_key` is a MySQL 8 stored generated `UNIQUE` column: `CASE WHEN vendor_id IS NULL OR normalized_invoice_number IS NULL OR status IN ('Extraction Failed', 'Duplicate') THEN NULL ELSE CONCAT(vendor_id, ':', normalized_invoice_number) END`. Unsigned integer `vendor_id` prevents cross-vendor delimiter collisions, `NULL` values never conflict, `Rejected` invoices remain registered against resubmission, and `Duplicate` (`S05`) / `Extraction Failed` rows can still be stored cleanly.
4. **Concurrent approval & cumulative billing lock:** `POST /invoices/{id}/approve` locks the parent `purchase_orders` and `po_lines` rows (`SELECT ... FOR UPDATE`) before re-checking `SUM(approved billed qty) + current_qty <= accepted_received_qty`, guaranteeing two concurrent approvals cannot overbill the same PO/GRN.
5. **Nullable pointer FKs & logical HSN lookup:** `invoices.current_extraction_attempt_id` and `invoices.current_matching_run_id` are nullable pointer references updated after child inserts, and `users` links to `invoices` via three distinct roles (`uploaded_by`, `approved_by`, `rejected_by`). `hsn_rates` is queried logically by `hsn_code` + effective-date time-of-supply lookup rather than a rigid FK so missing HSN codes can be persisted and raise `HSN_MISSING` Warnings.
6. **Audit hash chain & singleton serialization:** `audit_chain_state` holds exactly one pre-initialized row (`id TINYINT UNSIGNED NOT NULL DEFAULT 1` with `autoincrement=False` — no `AUTO_INCREMENT`, since MySQL 8 Error 3818 forbids `CHECK` constraints on `AUTO_INCREMENT` columns — `CHECK (id = 1)`, idempotently seeded with `(id=1, current_sequence_no=0, genesis SHA256)` via `ON DUPLICATE KEY UPDATE id = id`) before any audit event can be written. Every `audit_events` append locks `audit_chain_state WHERE id = 1` with `SELECT ... FOR UPDATE` inside a database transaction, inserts the next `sequence_no`/`prev_hash`/`event_hash` row into `audit_events`, updates `audit_chain_state`, and commits atomically (rolling back both on failure). Missing singleton state raises `AuditChainNotInitializedError` instead of auto-creating a chain. The runtime DB user has `INSERT`/`SELECT` only on `audit_events` (no `UPDATE`/`DELETE`) and `SELECT`/`UPDATE` only on `audit_chain_state` (no `INSERT`/`DELETE`).
