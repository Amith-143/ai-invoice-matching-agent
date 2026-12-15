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


def test_initial_setup_status_and_first_admin_registration_lifecycle(fastapi_app, clean_db) -> None:
    from sqlalchemy import select
    from app.db.models.audit import AuditEvent
    from app.db.models.auth import Role, User, UserRole

    client = TestClient(fastapi_app)

    # 1. Empty database reports setup_required=True without exposing user details
    status_res = client.get("/api/v1/auth/setup-status")
    assert status_res.status_code == 200
    assert status_res.json() == {"setup_required": True}

    me_unauth = client.get("/api/v1/auth/me")
    assert me_unauth.status_code == 401
    assert me_unauth.json()["error_code"] == "UNAUTHENTICATED"
    assert me_unauth.json()["details"]["setup_required"] is True

    # 2. Invalid registration payloads and role escalation attempts are rejected
    bad_mismatch = client.post(
        "/api/v1/auth/setup",
        json={
            "full_name": "Amith Kumar",
            "username": "amith.admin",
            "email": "amith@deccanretail.in",
            "password": "AdminPass#2026",
            "confirm_password": "DifferentPass#2026",
        },
    )
    assert bad_mismatch.status_code == 422

    bad_role_escalation = client.post(
        "/api/v1/auth/setup",
        json={
            "full_name": "Amith Kumar",
            "username": "amith.admin",
            "email": "amith@deccanretail.in",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
            "roles": ["Reviewer"],
        },
    )
    assert bad_role_escalation.status_code == 422

    bad_short_pw = client.post(
        "/api/v1/auth/setup",
        json={
            "full_name": "Amith Kumar",
            "username": "amith.admin",
            "email": "amith@deccanretail.in",
            "password": "short",
            "confirm_password": "short",
        },
    )
    assert bad_short_pw.status_code == 422

    # 3. Valid first-time setup creates exactly one Admin, stores Argon2id hash, and sets session cookie
    create_res = client.post(
        "/api/v1/auth/setup",
        json={
            "full_name": "Amith Kumar",
            "username": "amith.admin",
            "email": "AMITH@DeccanRetail.in",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert create_res.status_code == 201
    body = create_res.json()
    assert body["user"]["full_name"] == "Amith Kumar"
    assert body["user"]["username"] == "amith.admin"
    assert body["user"]["email"] == "amith@deccanretail.in"
    assert body["user"]["roles"] == ["Admin"]
    assert "password" not in str(body).lower()
    assert "$argon2id$" not in str(body)
    csrf = body["csrf_token"]
    assert csrf

    set_cookie = create_res.headers.get("set-cookie", "")
    assert "session_id=" in set_cookie
    assert "HttpOnly" in set_cookie

    # Verify DB state directly in invoice_agent_test
    with clean_db() as db:
        users = db.execute(select(User)).scalars().all()
        assert len(users) == 1
        user = users[0]
        assert user.full_name == "Amith Kumar"
        assert user.username == "amith.admin"
        assert user.email == "amith@deccanretail.in"
        assert user.password_hash.startswith("$argon2id$")
        assert "AdminPass#2026" not in user.password_hash

        role_names = db.execute(
            select(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id)
        ).scalars().all()
        assert role_names == ["Admin"]

        bootstrap_event = db.execute(
            select(AuditEvent).where(AuditEvent.action == "USER_BOOTSTRAP_ADMIN_CREATED")
        ).scalar_one()
        assert bootstrap_event.entity_id == str(user.id)
        assert bootstrap_event.after_json == {
            "full_name": "Amith Kumar",
            "username": "amith.admin",
            "email": "amith@deccanretail.in",
            "roles": ["Admin"],
        }

    # 4. Subsequent setup attempts are blocked permanently
    assert client.get("/api/v1/auth/setup-status").json() == {"setup_required": False}
    second_res = client.post(
        "/api/v1/auth/setup",
        json={
            "full_name": "Second Admin",
            "username": "second.admin",
            "email": "second@deccanretail.in",
            "password": "AdminPass#2026",
            "confirm_password": "AdminPass#2026",
        },
    )
    assert second_res.status_code == 403
    assert second_res.json()["error_code"] == "SETUP_ALREADY_COMPLETED"

    # 5. Logout works with CSRF, /auth/me reports setup_required=False, and normal Sign In works
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    me_after_logout = client.get("/api/v1/auth/me")
    assert me_after_logout.status_code == 401
    assert me_after_logout.json()["details"]["setup_required"] is False

    bad_login = client.post(
        "/api/v1/auth/login",
        json={"username": "amith.admin", "password": "WrongPassword#1"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/v1/auth/login",
        json={"username": "amith.admin", "password": "AdminPass#2026"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["user"]["roles"] == ["Admin"]


def test_concurrent_initial_setup_requests_allow_only_single_admin(fastapi_app, clean_db) -> None:
    import threading
    from sqlalchemy import select
    from app.db.models.auth import User

    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker(idx: int) -> None:
        client = TestClient(fastapi_app)
        barrier.wait(timeout=10)
        res = client.post(
            "/api/v1/auth/setup",
            json={
                "full_name": f"Concurrent Admin {idx}",
                "username": f"concurrent.admin.{idx}",
                "email": f"concurrent{idx}@deccanretail.in",
                "password": "AdminPass#2026",
                "confirm_password": "AdminPass#2026",
            },
        )
        with lock:
            results.append((res.status_code, res.json()))

    threads = [threading.Thread(target=worker, args=(1,)), threading.Thread(target=worker, args=(2,))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == 2
    status_codes = sorted(code for code, _ in results)
    assert status_codes == [201, 403]
    loser_payload = next(payload for code, payload in results if code == 403)
    assert loser_payload["error_code"] == "SETUP_ALREADY_COMPLETED"

    with clean_db() as db:
        users = db.execute(select(User)).scalars().all()
        assert len(users) == 1


def test_admin_user_provisioning_rbac_validation_and_login(fastapi_app, seed_users, clean_db) -> None:
    # Non-Admin (Reviewer) cannot list or provision users
    rev_client = TestClient(fastapi_app)
    r_login = rev_client.post("/api/v1/auth/login", json={"username": "reviewer1", "password": "TestPass#2026"})
    assert r_login.status_code == 200
    r_csrf = r_login.json()["csrf_token"]
    assert rev_client.get("/api/v1/admin/users").status_code == 403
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
                "roles": ["Admin"],
            },
        ).status_code
        == 403
    )

    # Admin must provide CSRF token to create user
    adm_client = TestClient(fastapi_app)
    a_login = adm_client.post("/api/v1/auth/login", json={"username": "admin1", "password": "TestPass#2026"})
    assert a_login.status_code == 200
    a_csrf = a_login.json()["csrf_token"]

    no_csrf = adm_client.post(
        "/api/v1/admin/users",
        json={
            "full_name": "No Csrf User",
            "username": "nocsrf.user",
            "email": "nocsrf@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
            "roles": ["Uploader"],
        },
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error_code"] == "CSRF_INVALID"

    # Admin provisions Uploader user with valid CSRF
    created = adm_client.post(
        "/api/v1/admin/users",
        headers={"X-CSRF-Token": a_csrf},
        json={
            "full_name": "Kiran Uploader",
            "username": "kiran.new",
            "email": "kiran.new@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
            "roles": ["Uploader"],
        },
    )
    assert created.status_code == 201
    created_body = created.json()
    assert created_body["username"] == "kiran.new"
    assert created_body["full_name"] == "Kiran Uploader"
    assert created_body["roles"] == ["Uploader"]
    assert "password_hash" not in created_body

    # Duplicate username rejected with 409
    dup = adm_client.post(
        "/api/v1/admin/users",
        headers={"X-CSRF-Token": a_csrf},
        json={
            "full_name": "Duplicate User",
            "username": "kiran.new",
            "email": "other@deccanretail.in",
            "password": "UserPass#2026",
            "confirm_password": "UserPass#2026",
            "roles": ["Reviewer"],
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "USER_ALREADY_EXISTS"

    # Newly provisioned user can sign in and has only assigned Uploader role
    new_client = TestClient(fastapi_app)
    new_login = new_client.post(
        "/api/v1/auth/login",
        json={"username": "kiran.new", "password": "UserPass#2026"},
    )
    assert new_login.status_code == 200
    assert new_login.json()["user"]["roles"] == ["Uploader"]

    # List endpoint omits hashes
    listed = adm_client.get("/api/v1/admin/users")
    assert listed.status_code == 200
    assert listed.json()["total"] == 6
    assert "password_hash" not in str(listed.json())

