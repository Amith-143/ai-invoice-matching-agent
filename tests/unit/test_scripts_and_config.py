"""Unit tests for health endpoint, grant narrowing/revocation, and auth/cookie config guards."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from app.auth.service import login_user, resolve_session
from app.core.config import Settings
from app.main import create_app

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from apply_app_grants import (  # noqa: E402
    STANDARD_TABLES,
    STANDARD_TABLE_ALLOWED,
    _assert_safe_identifier,
    apply_grants_for_database,
    build_grant_statements,
    build_table_revoke_statement,
    compute_unexpected_privileges,
)


class _HealthySession:
    def execute(self, _stmt):
        return 1

    def close(self):
        return None


class _BrokenSession:
    def execute(self, _stmt):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def close(self):
        return None


class _FakeResult:
    def __init__(self, rows: list[str]):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)


class _FakeGrantConnection:
    """In-memory fake SQLAlchemy connection to test apply_grants_for_database without live MySQL."""

    def __init__(self) -> None:
        self.executed_sql: list[str] = []

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self.executed_sql.append(sql)
        if "information_schema.SCHEMA_PRIVILEGES" in sql:
            if "IS_GRANTABLE = 'YES'" in sql and params["g"] == "'invoice_migrator'@'127.0.0.1'":
                return _FakeResult(["SELECT"])
            if params["g"] == "'invoice_app_user'@'127.0.0.1'":
                return _FakeResult(["SELECT"])
            return _FakeResult([])
        if "information_schema.TABLE_PRIVILEGES" in sql:
            tbl = params["tbl"]
            grantee = params["g"]
            if grantee == "'invoice_app_user'@'127.0.0.1'":
                if tbl == "alembic_version":
                    return _FakeResult(["SELECT"])
                if tbl == "users":
                    return _FakeResult(["SELECT", "INSERT", "UPDATE", "DELETE", "DROP", "ALTER"])
                if tbl == "audit_events":
                    return _FakeResult(["SELECT", "INSERT", "UPDATE", "DELETE"])
                if tbl == "audit_chain_state":
                    return _FakeResult(["SELECT", "INSERT", "UPDATE", "DELETE"])
            return _FakeResult([])
        return _FakeResult([])

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeEngine:
    def __init__(self) -> None:
        self.conn = _FakeGrantConnection()
        self.disposed = False

    def begin(self):
        return self.conn

    def dispose(self):
        self.disposed = True


def test_health_endpoint_returns_200_when_db_healthy() -> None:
    app = create_app(
        settings=Settings(APP_ENV="test", COOKIE_SECURE=False, CSRF_SECRET="test-secret"),
        session_factory=lambda: _HealthySession(),  # type: ignore[arg-type]
    )
    res = TestClient(app).get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "database": "ok"}


def test_health_endpoint_returns_503_when_db_unavailable() -> None:
    app = create_app(
        settings=Settings(APP_ENV="test", COOKIE_SECURE=False, CSRF_SECRET="test-secret"),
        session_factory=lambda: _BrokenSession(),  # type: ignore[arg-type]
    )
    res = TestClient(app).get("/api/v1/health")
    assert res.status_code == 503
    assert res.json()["error_code"] == "DATABASE_UNAVAILABLE"


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "",
        "invoice_agent; DROP DATABASE mysql",
        "bad-name",
        "user' OR '1'='1",
        "db.table",
        "name with space",
    ],
)
def test_apply_app_grants_rejects_unsafe_identifiers(unsafe_name: str) -> None:
    with pytest.raises(ValueError, match="Unsafe"):
        _assert_safe_identifier(unsafe_name, "database_name")

    with pytest.raises(ValueError, match="Unsafe"):
        apply_grants_for_database(unsafe_name, admin_user="root", admin_password="unused")


def test_compute_unexpected_privileges_and_revoke_builder() -> None:
    extra = compute_unexpected_privileges(
        ["SELECT", "insert", "ALTER", "DROP", "TRIGGER"],
        STANDARD_TABLE_ALLOWED,
    )
    assert extra == ["ALTER", "DROP", "TRIGGER"]
    revoke_sql = build_table_revoke_statement("invoice_agent", "users", extra, "'invoice_app_user'@'localhost'")
    assert revoke_sql == "REVOKE ALTER, DROP, TRIGGER ON `invoice_agent`.`users` FROM 'invoice_app_user'@'localhost'"
    assert build_table_revoke_statement("invoice_agent", "users", [], "'invoice_app_user'@'localhost'") is None


def test_apply_grants_revokes_unexpected_standard_and_audit_privileges_before_granting() -> None:
    fake_engine = _FakeEngine()
    apply_grants_for_database(
        "invoice_agent",
        admin_user="root",
        admin_password="short-lived-password",
        engine_factory=lambda _url: fake_engine,  # type: ignore[arg-type]
    )
    assert fake_engine.disposed is True
    sql_list = fake_engine.conn.executed_sql

    assert "REVOKE GRANT OPTION ON `invoice_agent`.* FROM 'invoice_migrator'@'127.0.0.1'" in sql_list
    assert "REVOKE ALL PRIVILEGES ON `invoice_agent`.* FROM 'invoice_app_user'@'127.0.0.1'" in sql_list
    assert "REVOKE ALL PRIVILEGES ON `invoice_agent`.`alembic_version` FROM 'invoice_app_user'@'127.0.0.1'" in sql_list
    assert "REVOKE ALTER, DROP ON `invoice_agent`.`users` FROM 'invoice_app_user'@'127.0.0.1'" in sql_list
    assert "REVOKE DELETE, UPDATE ON `invoice_agent`.`audit_events` FROM 'invoice_app_user'@'127.0.0.1'" in sql_list
    assert "REVOKE DELETE, INSERT ON `invoice_agent`.`audit_chain_state` FROM 'invoice_app_user'@'127.0.0.1'" in sql_list

    # Revoke on users must execute strictly before GRANT on users
    revoke_idx = sql_list.index("REVOKE ALTER, DROP ON `invoice_agent`.`users` FROM 'invoice_app_user'@'127.0.0.1'")
    grant_idx = sql_list.index(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON `invoice_agent`.`users` TO 'invoice_app_user'@'127.0.0.1'"
    )
    assert revoke_idx < grant_idx


def test_build_grant_statements_enforces_least_privilege() -> None:
    stmts = build_grant_statements("invoice_agent", "invoice_app_user")
    joined = "\n".join(stmts)
    assert len(STANDARD_TABLES) == 20
    assert "alembic_version" not in joined
    assert "WITH GRANT OPTION" not in joined
    assert "GRANT SELECT, INSERT ON `invoice_agent`.`audit_events` TO 'invoice_app_user'@'127.0.0.1'" in stmts
    assert "GRANT SELECT, UPDATE ON `invoice_agent`.`audit_chain_state` TO 'invoice_app_user'@'localhost'" in stmts


def test_production_cookie_configuration_requires_secure_flag() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE must be True"):
        Settings(APP_ENV="production", COOKIE_SECURE=False)

    prod_ok = Settings(APP_ENV="production", COOKIE_SECURE=True)
    assert prod_ok.COOKIE_SECURE is True


def test_unused_session_signing_secret_removed_from_settings() -> None:
    assert "SESSION_SIGNING_SECRET" not in Settings.model_fields


@pytest.mark.parametrize("bad_secret", ["", "CHANGE_ME_GENERATE_RANDOM_64_HEX"])
def test_placeholder_or_empty_csrf_secret_rejected(bad_secret: str) -> None:
    cfg = Settings(APP_ENV="test", COOKIE_SECURE=False, CSRF_SECRET=bad_secret)
    dummy_db = _HealthySession()

    with pytest.raises(RuntimeError, match="CSRF_SECRET"):
        login_user(dummy_db, cfg, username="reviewer1", password="Password#123")  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="CSRF_SECRET"):
        resolve_session(dummy_db, cfg, "some-cookie-value")  # type: ignore[arg-type]


def test_build_mysql_url_preserves_special_password_characters_without_mangling() -> None:
    sample_pw = "Ab3!#%^*_-=XyZ9876543210"
    cfg = Settings(
        APP_ENV="test",
        COOKIE_SECURE=False,
        DB_HOST="127.0.0.1",
        DB_PORT=3306,
        DB_NAME="invoice_agent",
        DB_APP_USER="invoice_app_user",
        DB_APP_PASSWORD=sample_pw,
    )
    url = cfg.build_mysql_url(use_migrator=False, database_name="invoice_agent_test")
    assert url.username == "invoice_app_user"
    assert url.password == sample_pw
    assert url.host == "127.0.0.1"
    assert url.port == 3306
    assert url.database == "invoice_agent_test"
