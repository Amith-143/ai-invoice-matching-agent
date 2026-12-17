"""Integration tests for Argon2id login, HTTP-only cookies, CSRF, expiry, logout, and RBAC."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.auth.dependencies import (
    AuthContext,
    can_perform_reviewer_action,
    can_view_all_audit_logs,
    can_view_invoice_record,
    ensure_not_self_approval,
    require_roles,
    require_roles_with_csrf,
)
from app.core.security import sha256_hex
from app.db.base import utc_now
from app.db.models.auth import UserSession

pytestmark = pytest.mark.integration


def _register_probe_routes(app) -> None:
    """Attach temporary in-test probe routes to verify RBAC & self-approval dependencies."""

    @app.get("/_test/reviewer-only")
    def _rev(ctx: AuthContext = Depends(require_roles("Reviewer"))):
        return {"ok": True, "user": ctx.user.username}

    @app.get("/_test/admin-only")
    def _adm(ctx: AuthContext = Depends(require_roles("Admin"))):
        return {"ok": True, "user": ctx.user.username}

    @app.post("/_test/reviewer-mutate/{uploaded_by}")
    def _rev_mut(uploaded_by: int, ctx: AuthContext = Depends(require_roles_with_csrf("Reviewer"))):
        ensure_not_self_approval(uploaded_by=uploaded_by, actor_user_id=ctx.user.id)
        return {"ok": True, "actor": ctx.user.username}


def test_login_cookie_flags_csrf_me_and_logout(fastapi_app, seed_users, clean_db) -> None:
    _register_probe_routes(fastapi_app)
    client = TestClient(fastapi_app)

    # Bad credentials -> 401
    bad = client.post("/api/v1/auth/login", json={"username": "reviewer1", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["error_code"] == "INVALID_CREDENTIALS"

    # Disabled user -> 403
    dis = client.post("/api/v1/auth/login", json={"username": "disabled1", "password": "TestPass#2026"})
    assert dis.status_code == 403
    assert dis.json()["error_code"] == "ACCOUNT_DISABLED"

    # Valid login
    res = client.post("/api/v1/auth/login", json={"username": "reviewer1", "password": "TestPass#2026"})
    assert res.status_code == 200
    body = res.json()
    assert body["user"]["username"] == "reviewer1"
    assert body["user"]["roles"] == ["Reviewer"]
    csrf = body["csrf_token"]
    assert csrf

    set_cookie = res.headers.get("set-cookie", "")
    assert "session_id=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie or "SameSite=Lax" in set_cookie

    # /auth/me hydrates profile and same csrf token
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["csrf_token"] == csrf

    # Mutating route without X-CSRF-Token fails with 403
    no_csrf = client.post(f"/_test/reviewer-mutate/{seed_users['uploader1']}")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error_code"] == "CSRF_INVALID"

    # Mutating route with wrong X-CSRF-Token fails with 403
    bad_csrf = client.post(
        f"/_test/reviewer-mutate/{seed_users['uploader1']}",
        headers={"X-CSRF-Token": "tampered"},
    )
    assert bad_csrf.status_code == 403
    assert bad_csrf.json()["error_code"] == "CSRF_INVALID"

    # Mutating route with valid X-CSRF-Token succeeds
    ok_mut = client.post(
        f"/_test/reviewer-mutate/{seed_users['uploader1']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_mut.status_code == 200

    # Logout without CSRF fails; with CSRF revokes session
    assert client.post("/api/v1/auth/logout").status_code == 403
    out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_expired_session_rejected(fastapi_app, seed_users, clean_db) -> None:
    client = TestClient(fastapi_app)
    res = client.post("/api/v1/auth/login", json={"username": "uploader1", "password": "TestPass#2026"})
    assert res.status_code == 200
    raw_cookie = client.cookies.get("session_id")
    assert raw_cookie

    with clean_db() as db:
        sess = db.get(UserSession, sha256_hex(raw_cookie))
        assert sess is not None
        sess.expires_at = utc_now() - timedelta(minutes=1)
        db.commit()

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 401
    assert me.json()["error_code"] == "UNAUTHENTICATED"


def test_rbac_admin_vs_reviewer_and_no_self_approval(fastapi_app, seed_users, clean_db) -> None:
    _register_probe_routes(fastapi_app)

    # Admin logs in: allowed on /admin-only, DENIED on /reviewer-only
    admin_client = TestClient(fastapi_app)
    a_login = admin_client.post("/api/v1/auth/login", json={"username": "admin1", "password": "TestPass#2026"})
    assert a_login.status_code == 200
    a_csrf = a_login.json()["csrf_token"]
    assert admin_client.get("/_test/admin-only").status_code == 200
    assert admin_client.get("/_test/reviewer-only").status_code == 403
    assert (
        admin_client.post(
            f"/_test/reviewer-mutate/{seed_users['uploader1']}",
            headers={"X-CSRF-Token": a_csrf},
        ).status_code
        == 403
    )

    # Dual-role (Uploader + Reviewer): CANNOT review/approve own upload, CAN review others'
    dual_client = TestClient(fastapi_app)
    d_login = dual_client.post("/api/v1/auth/login", json={"username": "dual1", "password": "TestPass#2026"})
    assert d_login.status_code == 200
    d_csrf = d_login.json()["csrf_token"]

    self_attempt = dual_client.post(
        f"/_test/reviewer-mutate/{seed_users['dual1']}",
        headers={"X-CSRF-Token": d_csrf},
    )
    assert self_attempt.status_code == 403
    assert self_attempt.json()["error_code"] == "SELF_APPROVAL_FORBIDDEN"

    other_attempt = dual_client.post(
        f"/_test/reviewer-mutate/{seed_users['uploader1']}",
        headers={"X-CSRF-Token": d_csrf},
    )
    assert other_attempt.status_code == 200


def test_visibility_helpers(seed_users, clean_db) -> None:
    from app.auth.service import login_user
    from app.core.config import Settings

    cfg = Settings(
        APP_ENV="test",
        DB_NAME=Settings().DB_TEST_NAME,
        CSRF_SECRET="unit-test-csrf-secret",
    )
    with clean_db() as db:
        u_ctx, _ = login_user(db, cfg, username="uploader1", password="TestPass#2026")
        a_ctx, _ = login_user(db, cfg, username="admin1", password="TestPass#2026")
        r_ctx, _ = login_user(db, cfg, username="reviewer1", password="TestPass#2026")

        assert can_view_invoice_record(u_ctx, uploaded_by=seed_users["uploader1"]) is True
        assert can_view_invoice_record(u_ctx, uploaded_by=seed_users["dual1"]) is False
        assert can_view_invoice_record(a_ctx, uploaded_by=seed_users["uploader1"]) is True
        assert can_view_invoice_record(r_ctx, uploaded_by=seed_users["uploader1"]) is True

        assert can_perform_reviewer_action(a_ctx, uploaded_by=seed_users["uploader1"]) is False
        assert can_perform_reviewer_action(r_ctx, uploaded_by=seed_users["uploader1"]) is True

        assert can_view_all_audit_logs(a_ctx) is True
        assert can_view_all_audit_logs(r_ctx) is False
        assert can_view_all_audit_logs(u_ctx) is False


def test_protected_admin_setup_identity_binding_secret_and_single_admin_limit(
    fastapi_app,
    test_settings,
    clean_db,
) -> None:
    from pydantic import SecretStr
    from sqlalchemy import select
    from app.db.models.audit import AuditEvent
    from app.db.models.auth import Role, User, UserRole
    from app.main import create_app

    # 1. Unconfigured local bootstrap secret is disabled by default
    unconfigured_client = TestClient(fastapi_app)
    disabled_status = unconfigured_client.get("/api/v1/auth/admin/setup-status")
    assert disabled_status.status_code == 200
    assert disabled_status.json() == {
        "setup_required": True,
        "admin_initialized": False,
        "designated_admin_name": "Amith Ratna",
        "bootstrap_configured": False,
    }
    disabled_attempt = unconfigured_client.post(
        "/api/v1/auth/admin/setup",
        json={
            "full_name": "Amith Ratna",
            "username": "amith.ratna",
            "email": "amith@deccanretail.in",
            "bootstrap_secret": "AnySecretValue#1234",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert disabled_attempt.status_code == 403
    assert disabled_attempt.json()["error_code"] == "ADMIN_BOOTSTRAP_DISABLED"

    # 2. Configure isolated test settings for designated owner Amith Ratna
    configured_settings = test_settings.model_copy(
        update={
            "ADMIN_BOOTSTRAP_SECRET": SecretStr("TestOnlyBootstrapSecret#2026"),
            "DESIGNATED_ADMIN_FULL_NAME": "Amith Ratna",
            "DESIGNATED_ADMIN_USERNAME": "amith.ratna",
            "DESIGNATED_ADMIN_EMAIL": "amith@deccanretail.in",
        }
    )
    configured_app = create_app(settings=configured_settings, session_factory=clean_db)
    client = TestClient(configured_app)

    status_res = client.get("/api/v1/auth/admin/setup-status")
    assert status_res.status_code == 200
    assert status_res.json() == {
        "setup_required": True,
        "admin_initialized": False,
        "designated_admin_name": "Amith Ratna",
        "bootstrap_configured": True,
    }

    # Wrong bootstrap secret -> 403 INVALID_BOOTSTRAP_SECRET
    bad_secret = client.post(
        "/api/v1/auth/admin/setup",
        json={
            "full_name": "Amith Ratna",
            "username": "amith.ratna",
            "email": "amith@deccanretail.in",
            "bootstrap_secret": "WrongBootstrapSecret#999",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert bad_secret.status_code == 403
    assert bad_secret.json()["error_code"] == "INVALID_BOOTSTRAP_SECRET"

    # Wrong designated identity (even with right secret) -> 403 DESIGNATED_ADMIN_MISMATCH
    wrong_person = client.post(
        "/api/v1/auth/admin/setup",
        json={
            "full_name": "Amith Ratna",
            "username": "imposter.admin",
            "email": "amith@deccanretail.in",
            "bootstrap_secret": "TestOnlyBootstrapSecret#2026",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert wrong_person.status_code == 403
    assert wrong_person.json()["error_code"] == "DESIGNATED_ADMIN_MISMATCH"

    # Role escalation extra field rejected -> 422
    bad_role = client.post(
        "/api/v1/auth/admin/setup",
        json={
            "full_name": "Amith Ratna",
            "username": "amith.ratna",
            "email": "amith@deccanretail.in",
            "bootstrap_secret": "TestOnlyBootstrapSecret#2026",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
            "roles": ["Reviewer"],
        },
    )
    assert bad_role.status_code == 422

    # Employee registration BEFORE Admin setup does not block designated Admin initialization
    emp_client = TestClient(configured_app)
    emp_reg = emp_client.post(
        "/api/v1/auth/uploader/register",
        json={
            "full_name": "Early Uploader",
            "username": "early.uploader",
            "email": "early@deccanretail.in",
            "password": "UploaderPass#2026",
            "confirm_password": "UploaderPass#2026",
        },
    )
    assert emp_reg.status_code == 201
    assert emp_reg.json()["user"]["roles"] == ["Uploader"]

    # Designated owner completes protected initialization -> 201
    create_res = client.post(
        "/api/v1/auth/admin/setup",
        json={
            "full_name": "Amith Ratna",
            "username": "amith.ratna",
            "email": "AMITH@DeccanRetail.in",
            "bootstrap_secret": "TestOnlyBootstrapSecret#2026",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert create_res.status_code == 201
    body = create_res.json()
    assert body["user"]["full_name"] == "Amith Ratna"
    assert body["user"]["username"] == "amith.ratna"
    assert body["user"]["roles"] == ["Admin"]
    assert "bootstrap_secret" not in str(body).lower()
    assert "$argon2id$" not in str(body)
    csrf = body["csrf_token"]

    with clean_db() as db:
        user = db.execute(select(User).where(User.username == "amith.ratna")).scalar_one()
        assert user.password_hash.startswith("$argon2id$")
        role_names = db.execute(
            select(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id)
        ).scalars().all()
        assert role_names == ["Admin"]
        evt = db.execute(
            select(AuditEvent).where(AuditEvent.action == "USER_BOOTSTRAP_ADMIN_CREATED")
        ).scalar_one()
        assert evt.entity_id == str(user.id)

    # Second Admin setup permanently blocked
    after_status = client.get("/api/v1/auth/admin/setup-status").json()
    assert after_status["setup_required"] is False
    assert after_status["admin_initialized"] is True

    second_res = client.post(
        "/api/v1/auth/admin/setup",
        json={
            "full_name": "Amith Ratna",
            "username": "amith.ratna",
            "email": "amith@deccanretail.in",
            "bootstrap_secret": "TestOnlyBootstrapSecret#2026",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert second_res.status_code == 403
    assert second_res.json()["error_code"] == "SETUP_ALREADY_COMPLETED"

    # Admin cannot provision another Admin via /api/v1/admin/users
    second_admin_create = client.post(
        "/api/v1/admin/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "full_name": "Second Admin",
            "username": "second.admin",
            "email": "second@deccanretail.in",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
            "roles": ["Admin"],
        },
    )
    assert second_admin_create.status_code == 422

    # Logout and Sign In via Admin portal succeeds
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    good_login = client.post(
        "/api/v1/auth/login",
        json={"username": "amith.ratna", "password": "AdminPass#2026", "portal": "admin"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["user"]["roles"] == ["Admin"]


def test_concurrent_protected_admin_setup_allows_only_single_admin(test_settings, clean_db) -> None:
    import threading
    from pydantic import SecretStr
    from sqlalchemy import select
    from app.db.models.auth import Role, UserRole
    from app.main import create_app

    configured_settings = test_settings.model_copy(
        update={
            "ADMIN_BOOTSTRAP_SECRET": SecretStr("ConcurrentSecret#2026"),
            "DESIGNATED_ADMIN_FULL_NAME": "Amith Ratna",
            "DESIGNATED_ADMIN_USERNAME": "amith.ratna",
            "DESIGNATED_ADMIN_EMAIL": "amith@deccanretail.in",
        }
    )
    app = create_app(settings=configured_settings, session_factory=clean_db)

    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker() -> None:
        client = TestClient(app)
        barrier.wait(timeout=10)
        res = client.post(
            "/api/v1/auth/admin/setup",
            json={
                "full_name": "Amith Ratna",
                "username": "amith.ratna",
                "email": "amith@deccanretail.in",
                "bootstrap_secret": "ConcurrentSecret#2026",
                "password": "AdminPass#2026",
                "confirm_password": "AdminPass#2026",
            },
        )
        with lock:
            results.append((res.status_code, res.json()))

    threads = [threading.Thread(target=worker), threading.Thread(target=worker)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == 2
    assert sorted(code for code, _ in results) == [201, 403]

    with clean_db() as db:
        admin_ids = db.execute(
            select(UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.name == "Admin")
        ).scalars().all()
        assert len(admin_ids) == 1


def test_uploader_and_receiver_self_registration_and_portal_isolation(fastapi_app, clean_db) -> None:
    from sqlalchemy import select
    from app.db.models.auth import User

    up_client = TestClient(fastapi_app)

    # Role escalation in registration body is rejected
    bad_up = up_client.post(
        "/api/v1/auth/uploader/register",
        json={
            "full_name": "Role Hacker",
            "username": "hacker.u",
            "email": "hacker@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
            "roles": ["Admin"],
        },
    )
    assert bad_up.status_code == 422

    # Valid Uploader registration assigns only Uploader + Argon2id
    ok_up = up_client.post(
        "/api/v1/auth/uploader/register",
        json={
            "full_name": "Sita Uploader",
            "username": "sita.uploader",
            "email": "sita@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
        },
    )
    assert ok_up.status_code == 201
    assert ok_up.json()["user"]["roles"] == ["Uploader"]
    # Uploader cannot access Receiver or Admin endpoints
    assert up_client.get("/api/v1/receiver/purchase-orders").status_code == 403
    assert up_client.get("/api/v1/admin/overview").status_code == 403

    # Valid Receiver registration assigns only Receiver + Argon2id
    rec_client = TestClient(fastapi_app)
    ok_rec = rec_client.post(
        "/api/v1/auth/receiver/register",
        json={
            "full_name": "Ramesh Receiver",
            "username": "ramesh.receiver",
            "email": "ramesh@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
        },
    )
    assert ok_rec.status_code == 201
    assert ok_rec.json()["user"]["roles"] == ["Receiver"]
    # Receiver cannot access invoice queue, upload, audit, or admin
    assert rec_client.get("/api/v1/invoices").status_code == 403
    assert rec_client.get("/api/v1/audit").status_code == 403
    assert rec_client.get("/api/v1/admin/users").status_code == 403

    # Portal mismatch during Sign In rejects cross-portal login cleanly
    cross = TestClient(fastapi_app).post(
        "/api/v1/auth/login",
        json={"username": "sita.uploader", "password": "UserPass#2026", "portal": "admin"},
    )
    assert cross.status_code == 403
    assert cross.json()["error_code"] == "PORTAL_ROLE_MISMATCH"

    with clean_db() as db:
        for uname in ("sita.uploader", "ramesh.receiver"):
            u = db.execute(select(User).where(User.username == uname)).scalar_one()
            assert u.password_hash.startswith("$argon2id$")


def test_admin_user_provisioning_status_toggle_and_overview(fastapi_app, seed_users, clean_db) -> None:
    # Non-Admin (Reviewer) cannot list/provision users or read admin overview
    rev_client = TestClient(fastapi_app)
    r_login = rev_client.post("/api/v1/auth/login", json={"username": "reviewer1", "password": "TestPass#2026"})
    assert r_login.status_code == 200
    r_csrf = r_login.json()["csrf_token"]
    assert rev_client.get("/api/v1/admin/users").status_code == 403
    assert rev_client.get("/api/v1/admin/overview").status_code == 403
    assert (
        rev_client.post(
            "/api/v1/admin/users",
            headers={"X-CSRF-Token": r_csrf},
            json={
                "full_name": "Unauthorized User",
                "username": "unauth.u",
                "email": "unauth@deccanretail.in",
                "password": "UserPass#2026",
                "confirm_password": "UserPass#2026",
                "roles": ["Reviewer"],
            },
        ).status_code
        == 403
    )

    adm_client = TestClient(fastapi_app)
    a_login = adm_client.post("/api/v1/auth/login", json={"username": "admin1", "password": "TestPass#2026"})
    assert a_login.status_code == 200
    a_csrf = a_login.json()["csrf_token"]

    # Provision Receiver account with CSRF
    created = adm_client.post(
        "/api/v1/admin/users",
        headers={"X-CSRF-Token": a_csrf},
        json={
            "full_name": "Kiran Receiver",
            "username": "kiran.receiver",
            "email": "kiran.rec@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
            "roles": ["Receiver"],
        },
    )
    assert created.status_code == 201
    created_id = created.json()["id"]
    assert created.json()["roles"] == ["Receiver"]

    # Overview reflects role breakdown and config
    overview = adm_client.get("/api/v1/admin/overview")
    assert overview.status_code == 200
    ov_body = overview.json()
    assert ov_body["users_by_role"]["Receiver"] == 1
    assert len(ov_body["system_config"]) >= 7

    # Deactivate user revokes login access; Admin cannot deactivate self
    self_disable = adm_client.patch(
        f"/api/v1/admin/users/{seed_users['admin1']}/status",
        headers={"X-CSRF-Token": a_csrf},
        json={"is_active": False},
    )
    assert self_disable.status_code == 400

    disable_res = adm_client.patch(
        f"/api/v1/admin/users/{created_id}/status",
        headers={"X-CSRF-Token": a_csrf},
        json={"is_active": False},
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["is_active"] is False

    disabled_login = TestClient(fastapi_app).post(
        "/api/v1/auth/login",
        json={"username": "kiran.receiver", "password": "UserPass#2026", "portal": "receiver"},
    )
    assert disabled_login.status_code == 403
    assert disabled_login.json()["error_code"] == "ACCOUNT_DISABLED"


def test_cross_portal_role_enforcement_session_overwrite_revocation_and_logout(
    fastapi_app,
    seed_users,
    clean_db,
) -> None:
    from sqlalchemy import select
    from app.db.models.auth import Role, User, UserRole, UserSession

    # Seed a Receiver user
    with clean_db() as db:
        rec_role = db.execute(select(Role).where(Role.name == "Receiver")).scalar_one()
        from app.core.security import hash_password

        rec_user = User(
            full_name="Receiver Test",
            username="receiver_only",
            email="rec.only@deccan.local",
            password_hash=hash_password("TestPass#2026"),
        )
        db.add(rec_user)
        db.flush()
        db.add(UserRole(user_id=rec_user.id, role_id=rec_role.id))
        db.commit()

    # Scenario E: Admin, Receiver, and Reviewer are rejected at portal='uploader'
    for uname in ("admin1", "receiver_only", "reviewer1"):
        res = TestClient(fastapi_app).post(
            "/api/v1/auth/login",
            json={"username": uname, "password": "TestPass#2026", "portal": "uploader"},
        )
        assert res.status_code == 403
        assert res.json()["error_code"] == "PORTAL_ROLE_MISMATCH"
        assert "session_id" not in res.cookies

    # Cross-portal rejection for receiver/reviewer/admin
    assert (
        TestClient(fastapi_app)
        .post("/api/v1/auth/login", json={"username": "uploader1", "password": "TestPass#2026", "portal": "admin"})
        .status_code
        == 403
    )
    assert (
        TestClient(fastapi_app)
        .post("/api/v1/auth/login", json={"username": "uploader1", "password": "TestPass#2026", "portal": "receiver"})
        .status_code
        == 403
    )
    assert (
        TestClient(fastapi_app)
        .post("/api/v1/auth/login", json={"username": "uploader1", "password": "TestPass#2026", "portal": "reviewer"})
        .status_code
        == 403
    )

    # Uploader logs in, then logs out -> server session revoked & /auth/me returns 401
    client = TestClient(fastapi_app)
    up_login = client.post(
        "/api/v1/auth/login",
        json={"username": "uploader1", "password": "TestPass#2026", "portal": "uploader"},
    )
    assert up_login.status_code == 200
    up_csrf = up_login.json()["csrf_token"]
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.get("/api/v1/admin/overview").status_code == 403
    assert client.get("/api/v1/receiver/purchase-orders").status_code == 403

    logout_res = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": up_csrf})
    assert logout_res.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401

    # Re-logging into another account over an existing cookie revokes the old session row in DB
    switcher = TestClient(fastapi_app)
    s1 = switcher.post("/api/v1/auth/login", json={"username": "admin1", "password": "TestPass#2026", "portal": "admin"})
    assert s1.status_code == 200
    old_cookie = switcher.cookies.get("session_id")
    assert old_cookie
    s2 = switcher.post("/api/v1/auth/login", json={"username": "uploader1", "password": "TestPass#2026", "portal": "uploader"})
    assert s2.status_code == 200
    assert switcher.get("/api/v1/auth/me").json()["user"]["username"] == "uploader1"

    with clean_db() as db:
        from app.core.security import sha256_hex

        old_row = db.get(UserSession, sha256_hex(old_cookie))
        assert old_row is not None
        assert old_row.revoked_at is not None
