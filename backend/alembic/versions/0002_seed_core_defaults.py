"""Seed fixed RBAC roles, configurable tolerance defaults, and singleton audit_chain_state row.

Revision ID: 0002_seed_core_defaults
Revises: 0001_initial_schema
Create Date: 2026-12-10
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_seed_core_defaults"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GENESIS_HASH = hashlib.sha256(b"GENESIS").hexdigest()


def upgrade() -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    roles_stmt = sa.text(
        "INSERT INTO roles (name, description) VALUES (:name, :description) "
        "ON DUPLICATE KEY UPDATE name = name"
    )
    for role_row in (
        {"name": "Uploader", "description": "Upload invoice PDFs and view own submissions"},
        {
            "name": "Reviewer",
            "description": "Review invoices, correct fields, override eligible price variance, approve/reject",
        },
        {
            "name": "Admin",
            "description": "View all invoice records and audit logs; manage users, roles, masters, and config",
        },
    ):
        op.execute(roles_stmt.bindparams(**role_row))

    config_stmt = sa.text(
        "INSERT INTO system_config (config_key, config_value, value_type, description, updated_by, updated_at) "
        "VALUES (:config_key, :config_value, :value_type, :description, :updated_by, :updated_at) "
        "ON DUPLICATE KEY UPDATE config_key = config_key"
    )
    for cfg_row in (
        {
            "config_key": "price_tolerance_pct",
            "config_value": "0.01",
            "value_type": "decimal",
            "description": "Unit price tolerance percentage (1% of PO unit price)",
            "updated_by": None,
            "updated_at": now,
        },
        {
            "config_key": "price_tolerance_floor",
            "config_value": "0.50",
            "value_type": "decimal",
            "description": "Minimum absolute unit price tolerance floor in INR",
            "updated_by": None,
            "updated_at": now,
        },
        {
            "config_key": "line_arithmetic_tolerance",
            "config_value": "0.05",
            "value_type": "decimal",
            "description": "Maximum allowed line arithmetic variance in INR",
            "updated_by": None,
            "updated_at": now,
        },
        {
            "config_key": "invoice_total_tolerance",
            "config_value": "1.00",
            "value_type": "decimal",
            "description": "Maximum allowed invoice grand total variance in INR",
            "updated_by": None,
            "updated_at": now,
        },
        {
            "config_key": "max_round_off_abs",
            "config_value": "1.00",
            "value_type": "decimal",
            "description": "Maximum absolute value for one explicitly labelled supplier round-off line",
            "updated_by": None,
            "updated_at": now,
        },
        {
            "config_key": "possible_duplicate_days",
            "config_value": "7",
            "value_type": "int",
            "description": "Calendar-day window for same-vendor same-grand-total possible duplicate Warning",
            "updated_by": None,
            "updated_at": now,
        },
        {
            "config_key": "rapidfuzz_candidate_threshold",
            "config_value": "75",
            "value_type": "int",
            "description": "Minimum RapidFuzz similarity score for suggesting candidate PO line matches",
            "updated_by": None,
            "updated_at": now,
        },
    ):
        op.execute(config_stmt.bindparams(**cfg_row))

    chain_stmt = sa.text(
        "INSERT INTO audit_chain_state (id, current_sequence_no, current_head_hash, updated_at) "
        "VALUES (1, 0, :genesis_hash, :updated_at) "
        "ON DUPLICATE KEY UPDATE id = id"
    )
    op.execute(chain_stmt.bindparams(genesis_hash=GENESIS_HASH, updated_at=now))


def downgrade() -> None:
    op.execute("DELETE FROM audit_chain_state WHERE id = 1")
    op.execute(
        "DELETE FROM system_config WHERE config_key IN ("
        "'price_tolerance_pct','price_tolerance_floor','line_arithmetic_tolerance',"
        "'invoice_total_tolerance','max_round_off_abs','possible_duplicate_days','rapidfuzz_candidate_threshold')"
    )
    op.execute("DELETE FROM roles WHERE name IN ('Uploader','Reviewer','Admin')")
