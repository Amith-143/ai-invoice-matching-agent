"""Non-destructive, idempotent recovery for partial 0001_initial_schema MySQL state.

When 0001_initial_schema aborted on MySQL 8 Error 3818 at audit_chain_state, tables
1..20 already committed while alembic_version remained empty and audit_chain_state /
audit_events were absent. This helper verifies existing tables, creates only the
missing audit tables without dropping databases or deleting rows, stamps 0001 if
alembic_version is empty, and runs `alembic upgrade head` for 0002_seed_core_defaults.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

FIRST_20_TABLES = {
    "users",
    "roles",
    "user_roles",
    "user_sessions",
    "system_config",
    "vendors",
    "hsn_rates",
    "purchase_orders",
    "po_lines",
    "delivery_notes",
    "dn_lines",
    "uploaded_documents",
    "invoices",
    "invoice_lines",
    "extraction_attempts",
    "extraction_field_evidence",
    "matching_runs",
    "matching_findings",
    "field_corrections",
    "blocker_overrides",
}

CREATE_AUDIT_CHAIN_STATE_SQL = """
CREATE TABLE IF NOT EXISTS `audit_chain_state` (
    `id` TINYINT UNSIGNED NOT NULL DEFAULT 1,
    `current_sequence_no` BIGINT UNSIGNED NOT NULL,
    `current_head_hash` CHAR(64) NOT NULL,
    `updated_at` DATETIME(6) NOT NULL,
    CONSTRAINT `ck_audit_chain_state_singleton_row` CHECK (`id` = 1),
    CONSTRAINT `pk_audit_chain_state` PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
""".strip()

CREATE_AUDIT_EVENTS_SQL = """
CREATE TABLE IF NOT EXISTS `audit_events` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `sequence_no` BIGINT UNSIGNED NOT NULL,
    `invoice_id` BIGINT UNSIGNED NULL,
    `actor_id` BIGINT UNSIGNED NULL,
    `actor_role_snapshot` VARCHAR(80) NOT NULL,
    `action` VARCHAR(80) NOT NULL,
    `entity_type` VARCHAR(60) NOT NULL,
    `entity_id` VARCHAR(64) NOT NULL,
    `reason` TEXT NULL,
    `before_json` JSON NULL,
    `after_json` JSON NULL,
    `prev_hash` CHAR(64) NOT NULL,
    `event_hash` CHAR(64) NOT NULL,
    `created_at` DATETIME(6) NOT NULL,
    CONSTRAINT `pk_audit_events` PRIMARY KEY (`id`),
    CONSTRAINT `uq_audit_events_sequence_no` UNIQUE (`sequence_no`),
    CONSTRAINT `uq_audit_events_event_hash` UNIQUE (`event_hash`),
    CONSTRAINT `fk_audit_events_invoice_id_invoices` FOREIGN KEY (`invoice_id`) REFERENCES `invoices` (`id`) ON DELETE SET NULL,
    CONSTRAINT `fk_audit_events_actor_id_users` FOREIGN KEY (`actor_id`) REFERENCES `users` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
""".strip()


def recover_database(db_name: str) -> None:
    settings = get_settings()
    engine = create_engine(settings.build_mysql_url(use_migrator=True, database_name=db_name))
    try:
        inspector = inspect(engine)
        existing = set(inspector.get_table_names())
        alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        os.environ["ALEMBIC_DATABASE_NAME"] = db_name

        if existing - {"alembic_version"} == set():
            print(f"[{db_name}] Database has no application tables; running clean alembic upgrade head.")
            command.upgrade(alembic_cfg, "head")
            return

        missing_first_20 = sorted(FIRST_20_TABLES - existing)
        if missing_first_20:
            raise RuntimeError(
                f"[{db_name}] Unexpected partial state: missing pre-audit tables {missing_first_20}. "
                "Stop and inspect manually before taking any action."
            )

        with engine.begin() as conn:
            if "audit_chain_state" not in existing:
                print(f"[{db_name}] Creating missing audit_chain_state table (non-destructive)...")
                conn.execute(text(CREATE_AUDIT_CHAIN_STATE_SQL))
            if "audit_events" not in existing:
                print(f"[{db_name}] Creating missing audit_events table (non-destructive)...")
                conn.execute(text(CREATE_AUDIT_EVENTS_SQL))

        # Re-inspect to confirm index on audit_events
        inspector = inspect(engine)
        event_indexes = {ix["name"] for ix in inspector.get_indexes("audit_events")}
        if "ix_audit_events_inv_created" not in event_indexes:
            with engine.begin() as conn:
                conn.execute(
                    text("CREATE INDEX `ix_audit_events_inv_created` ON `audit_events` (`invoice_id`, `created_at`)")
                )

        # Stamp 0001_initial_schema only if alembic_version is empty
        with engine.connect() as conn:
            has_alembic_tbl = "alembic_version" in set(inspector.get_table_names())
            versions = (
                [r[0] for r in conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()]
                if has_alembic_tbl
                else []
            )

        if not versions:
            print(f"[{db_name}] Stamping alembic_version at 0001_initial_schema...")
            command.stamp(alembic_cfg, "0001_initial_schema")
        else:
            print(f"[{db_name}] Existing alembic_version: {versions}")

        print(f"[{db_name}] Running alembic upgrade head...")
        command.upgrade(alembic_cfg, "head")
        print(f"[{db_name}] Recovery and migration to head completed cleanly.")
    finally:
        os.environ.pop("ALEMBIC_DATABASE_NAME", None)
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Non-destructive recovery for partial 0001 MySQL schema.")
    parser.add_argument("--db", default="invoice_agent", help="Target database name (default: invoice_agent)")
    args = parser.parse_args()
    recover_database(args.db)


if __name__ == "__main__":
    main()
