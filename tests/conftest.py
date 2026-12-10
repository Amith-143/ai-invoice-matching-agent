"""Shared fixtures for Stage 2 MySQL 8 integration tests using dedicated invoice_agent_test DB."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.security import hash_password
from app.db.models.audit import AuditChainState
from app.db.models.auth import Role, User, UserRole
from app.db.session import create_mysql_engine, create_session_factory
from app.lifecycle.audit_service import GENESIS_HASH
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Load Settings targeting the dedicated test database (invoice_agent_test)."""
    cfg = Settings()
    if not cfg.DB_APP_PASSWORD.get_secret_value() or not cfg.DB_MIGRATION_PASSWORD.get_secret_value():
        pytest.skip("Local MySQL credentials not configured in .env for integration tests.")
    test_db = cfg.DB_TEST_NAME
    if not test_db.endswith("_test"):
        pytest.fail(f"Refusing to run integration tests against non-test database: {test_db}")
    return cfg.model_copy(
        update={
            "APP_ENV": "test",
            "DB_NAME": test_db,
            "COOKIE_SECURE": False,
        }
    )


@pytest.fixture(scope="session")
def migrated_test_db(test_settings: Settings):
    """Apply Alembic migrations cleanly to invoice_agent_test once per test session."""
    os.environ["ALEMBIC_DATABASE_NAME"] = test_settings.DB_TEST_NAME
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(alembic_cfg, "head")
    yield test_settings


@pytest.fixture(scope="session")
def app_engine(migrated_test_db: Settings):
    engine = create_mysql_engine(migrated_test_db, use_migrator=False, database_name=migrated_test_db.DB_TEST_NAME)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def migrator_engine(migrated_test_db: Settings):
    engine = create_mysql_engine(migrated_test_db, use_migrator=True, database_name=migrated_test_db.DB_TEST_NAME)
    yield engine
    engine.dispose()


@pytest.fixture()
def clean_db(migrator_engine, app_engine) -> sessionmaker[Session]:
    """Reset mutable test rows between tests using migrator privileges, then return app session factory."""
    with migrator_engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for tbl in (
            "audit_events",
            "blocker_overrides",
            "field_corrections",
            "matching_findings",
            "matching_runs",
            "extraction_field_evidence",
            "invoice_lines",
            "extraction_attempts",
            "invoices",
            "uploaded_documents",
            "dn_lines",
            "delivery_notes",
            "po_lines",
            "purchase_orders",
            "hsn_rates",
            "vendors",
            "user_sessions",
            "user_roles",
            "users",
        ):
            conn.execute(text(f"DELETE FROM {tbl}"))
        conn.execute(
            text(
                "INSERT INTO audit_chain_state (id, current_sequence_no, current_head_hash, updated_at) "
                "VALUES (1, 0, :genesis, UTC_TIMESTAMP(6)) "
                "ON DUPLICATE KEY UPDATE current_sequence_no = 0, "
                "current_head_hash = :genesis, updated_at = UTC_TIMESTAMP(6)"
            ),
            {"genesis": GENESIS_HASH},
        )
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

    return create_session_factory(app_engine)


@pytest.fixture()
def seed_users(clean_db: sessionmaker[Session]) -> dict[str, int]:
    """Create standard Uploader, Reviewer, Admin, and DualRole users in invoice_agent_test."""
    with clean_db() as db:
        roles = {r.name: r for r in db.query(Role).all()}
        pw_hash = hash_password("TestPass#2026")
        users = {
            "uploader1": User(username="uploader1", email="u1@deccan.local", password_hash=pw_hash),
            "reviewer1": User(username="reviewer1", email="r1@deccan.local", password_hash=pw_hash),
            "admin1": User(username="admin1", email="a1@deccan.local", password_hash=pw_hash),
            "dual1": User(username="dual1", email="d1@deccan.local", password_hash=pw_hash),
            "disabled1": User(
                username="disabled1", email="dis@deccan.local", password_hash=pw_hash, is_active=False
            ),
        }
        db.add_all(users.values())
        db.flush()

        db.add_all(
            [
                UserRole(user_id=users["uploader1"].id, role_id=roles["Uploader"].id),
                UserRole(user_id=users["reviewer1"].id, role_id=roles["Reviewer"].id),
                UserRole(user_id=users["admin1"].id, role_id=roles["Admin"].id),
                UserRole(user_id=users["dual1"].id, role_id=roles["Uploader"].id),
                UserRole(user_id=users["dual1"].id, role_id=roles["Reviewer"].id),
                UserRole(user_id=users["disabled1"].id, role_id=roles["Uploader"].id),
            ]
        )
        db.commit()
        return {k: u.id for k, u in users.items()}


@pytest.fixture()
def fastapi_app(test_settings: Settings, clean_db: sessionmaker[Session]):
    return create_app(settings=test_settings, session_factory=clean_db)
