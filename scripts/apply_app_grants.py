"""Apply and enforce explicit per-table least-privilege grants for invoice_app_user.

Runs strictly as a short-lived MySQL administrative operation (via hidden getpass prompt
or short-lived MYSQL_ADMIN_USER / MYSQL_ADMIN_PWD environment variables — NEVER stored in .env).
Re-running is idempotent and strips any widened permissions on invoice_app_user or invoice_migrator.
"""

from __future__ import annotations

import getpass
import os
import re
import sys
from pathlib import Path
from typing import Callable, Iterable, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]+$")
SAFE_PRIVILEGE_RE = re.compile(r"^[A-Z ]+$")

STANDARD_TABLES = (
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
)

STANDARD_TABLE_ALLOWED = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})
AUDIT_EVENTS_ALLOWED = frozenset({"SELECT", "INSERT"})
AUDIT_CHAIN_STATE_ALLOWED = frozenset({"SELECT", "UPDATE"})


def _assert_safe_identifier(value: str, label: str) -> str:
    if not value or not SAFE_IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"Unsafe {label}: {value!r}")
    return value


def _assert_safe_privilege(priv: str) -> str:
    cleaned = priv.upper().strip()
    if not cleaned or not SAFE_PRIVILEGE_RE.fullmatch(cleaned):
        raise ValueError(f"Unsafe MySQL privilege name: {priv!r}")
    return cleaned


def compute_unexpected_privileges(
    existing_privs: Iterable[str],
    allowed_privs: frozenset[str],
) -> list[str]:
    """Return sorted list of table privileges outside the allowed set."""
    normalized = {_assert_safe_privilege(p) for p in existing_privs if p and p.strip()}
    return sorted(normalized - allowed_privs)


def build_table_revoke_statement(
    database_name: str,
    table_name: str,
    privileges: Iterable[str],
    grantee: str,
) -> Optional[str]:
    """Build a safe REVOKE statement for unexpected table privileges, or None if none exist."""
    db_ident = _assert_safe_identifier(database_name, "database_name")
    tbl_ident = _assert_safe_identifier(table_name, "table_name")
    clean_privs = sorted({_assert_safe_privilege(p) for p in privileges if p and p.strip()})
    if not clean_privs:
        return None
    return f"REVOKE {', '.join(clean_privs)} ON `{db_ident}`.`{tbl_ident}` FROM {grantee}"


def build_grant_statements(database_name: str, app_user: str) -> list[str]:
    """Build deterministic per-table GRANT statements enforcing least privilege."""
    db_ident = _assert_safe_identifier(database_name, "database_name")
    user_ident = _assert_safe_identifier(app_user, "DB_APP_USER")

    stmts: list[str] = []
    for host in ("127.0.0.1", "localhost"):
        for tbl in STANDARD_TABLES:
            stmts.append(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{db_ident}`.`{tbl}` TO '{user_ident}'@'{host}'"
            )
        stmts.append(f"GRANT SELECT, INSERT ON `{db_ident}`.`audit_events` TO '{user_ident}'@'{host}'")
        stmts.append(f"GRANT SELECT, UPDATE ON `{db_ident}`.`audit_chain_state` TO '{user_ident}'@'{host}'")
    return stmts


def _query_table_privileges(conn, grantee: str, db_ident: str, table_name: str) -> list[str]:
    return list(
        conn.execute(
            text(
                "SELECT PRIVILEGE_TYPE FROM information_schema.TABLE_PRIVILEGES "
                "WHERE GRANTEE = :g AND TABLE_SCHEMA = :db AND TABLE_NAME = :tbl"
            ),
            {"g": grantee, "db": db_ident, "tbl": table_name},
        ).scalars().all()
    )


def apply_grants_for_database(
    database_name: str,
    *,
    admin_user: str,
    admin_password: str,
    engine_factory: Optional[Callable[[URL], Engine]] = None,
) -> None:
    """Enforce exact least-privilege grants using short-lived administrative credentials."""
    settings = get_settings()
    db_ident = _assert_safe_identifier(database_name, "database_name")
    app_user = _assert_safe_identifier(settings.DB_APP_USER, "DB_APP_USER")
    migrator_user = _assert_safe_identifier(settings.DB_MIGRATION_USER, "DB_MIGRATION_USER")

    admin_url = URL.create(
        drivername="mysql+pymysql",
        username=admin_user,
        password=admin_password,
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        database=db_ident,
        query={"charset": "utf8mb4"},
    )
    engine = engine_factory(admin_url) if engine_factory else create_engine(admin_url, future=True)
    try:
        with engine.begin() as conn:
            for host in ("127.0.0.1", "localhost"):
                app_grantee = f"'{app_user}'@'{host}'"
                mig_grantee = f"'{migrator_user}'@'{host}'"

                # 1. Strip GRANT OPTION from invoice_migrator if ever accidentally granted
                mig_grantable = conn.execute(
                    text(
                        "SELECT PRIVILEGE_TYPE FROM information_schema.SCHEMA_PRIVILEGES "
                        "WHERE GRANTEE = :g AND TABLE_SCHEMA = :db AND IS_GRANTABLE = 'YES'"
                    ),
                    {"g": mig_grantee, "db": db_ident},
                ).scalars().all()
                if mig_grantable:
                    conn.execute(text(f"REVOKE GRANT OPTION ON `{db_ident}`.* FROM {mig_grantee}"))

                # 2. Strip any schema-level privileges from invoice_app_user
                schema_privs = conn.execute(
                    text(
                        "SELECT PRIVILEGE_TYPE FROM information_schema.SCHEMA_PRIVILEGES "
                        "WHERE GRANTEE = :g AND TABLE_SCHEMA = :db"
                    ),
                    {"g": app_grantee, "db": db_ident},
                ).scalars().all()
                if schema_privs:
                    conn.execute(text(f"REVOKE ALL PRIVILEGES ON `{db_ident}`.* FROM {app_grantee}"))

                # 3. Strip any access on alembic_version from invoice_app_user
                alembic_privs = _query_table_privileges(conn, app_grantee, db_ident, "alembic_version")
                if alembic_privs:
                    conn.execute(
                        text(f"REVOKE ALL PRIVILEGES ON `{db_ident}`.`alembic_version` FROM {app_grantee}")
                    )

                # 4. Inspect EVERY standard application table and revoke unexpected privileges
                for std_tbl in STANDARD_TABLES:
                    std_privs = _query_table_privileges(conn, app_grantee, db_ident, std_tbl)
                    unexpected = compute_unexpected_privileges(std_privs, STANDARD_TABLE_ALLOWED)
                    revoke_stmt = build_table_revoke_statement(db_ident, std_tbl, unexpected, app_grantee)
                    if revoke_stmt:
                        conn.execute(text(revoke_stmt))

                # 5. Strip any disallowed table privileges on audit_events and audit_chain_state
                ae_privs = _query_table_privileges(conn, app_grantee, db_ident, "audit_events")
                extra_ae = compute_unexpected_privileges(ae_privs, AUDIT_EVENTS_ALLOWED)
                revoke_ae = build_table_revoke_statement(db_ident, "audit_events", extra_ae, app_grantee)
                if revoke_ae:
                    conn.execute(text(revoke_ae))

                acs_privs = _query_table_privileges(conn, app_grantee, db_ident, "audit_chain_state")
                extra_acs = compute_unexpected_privileges(acs_privs, AUDIT_CHAIN_STATE_ALLOWED)
                revoke_acs = build_table_revoke_statement(
                    db_ident, "audit_chain_state", extra_acs, app_grantee
                )
                if revoke_acs:
                    conn.execute(text(revoke_acs))

            # 6. Apply exact per-table least-privilege grants
            for stmt in build_grant_statements(db_ident, app_user):
                conn.execute(text(stmt))
            conn.execute(text("FLUSH PRIVILEGES"))
    finally:
        engine.dispose()


if __name__ == "__main__":
    cfg = get_settings()
    target = os.getenv("TARGET_DB_NAME") or cfg.DB_NAME
    adm_user = os.getenv("MYSQL_ADMIN_USER") or "root"
    adm_pwd = os.getenv("MYSQL_ADMIN_PWD")
    if not adm_pwd:
        adm_pwd = getpass.getpass(f"Enter MySQL admin password for '{adm_user}' (not saved): ")
    apply_grants_for_database(target, admin_user=adm_user, admin_password=adm_pwd)
    print(f"Applied least-privilege table grants on {target}.")
