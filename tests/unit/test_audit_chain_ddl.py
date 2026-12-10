"""Offline MySQL 8 DDL checks for singleton audit_chain_state (Error 3818 guard)."""

from __future__ import annotations

import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable

from app.db.models.audit import AuditChainState

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"


def _extract_create_table_block(sql_text: str, table_name: str) -> str:
    marker = f"CREATE TABLE {table_name}"
    start = sql_text.index(marker)
    end = sql_text.index(";", start)
    return sql_text[start : end + 1]


def test_orm_audit_chain_state_mysql_ddl_has_no_auto_increment_and_preserves_check() -> None:
    ddl = str(CreateTable(AuditChainState.__table__).compile(dialect=mysql.dialect()))
    assert "AUTO_INCREMENT" not in ddl.upper()
    assert "TINYINT UNSIGNED NOT NULL DEFAULT '1'" in ddl or "TINYINT UNSIGNED NOT NULL DEFAULT 1" in ddl
    assert "CHECK (id = 1)" in ddl
    assert "PRIMARY KEY (id)" in ddl


def test_alembic_0001_audit_chain_state_sql_has_no_auto_increment_and_preserves_check() -> None:
    buf = io.StringIO()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.output_buffer = buf
    command.upgrade(cfg, "head", sql=True)

    full_sql = buf.getvalue()
    block = _extract_create_table_block(full_sql, "audit_chain_state")
    assert "AUTO_INCREMENT" not in block.upper()
    assert "TINYINT UNSIGNED NOT NULL DEFAULT '1'" in block or "TINYINT UNSIGNED NOT NULL DEFAULT 1" in block
    assert "CHECK (id = 1)" in block
    assert "PRIMARY KEY (id)" in block
    assert "INSERT INTO audit_chain_state" in full_sql
    assert "ON DUPLICATE KEY UPDATE id = id" in full_sql
