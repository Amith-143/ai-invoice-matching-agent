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
