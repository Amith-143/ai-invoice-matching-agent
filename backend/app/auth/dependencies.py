"""FastAPI dependencies for cookie session auth, CSRF protection, and RBAC separation."""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from app.auth.service import AuthContext, AuthError, SESSION_COOKIE_NAME, resolve_session
from app.core.config import Settings
from app.core.security import constant_time_equals, sha256_hex

MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Generator[Session, None, None]:
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthContext:
    """Authenticate caller strictly from the HTTP-only session cookie."""
    raw_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    return resolve_session(db, settings, raw_cookie)


def verify_csrf(
    request: Request,
    auth_ctx: AuthContext = Depends(get_current_user),
) -> AuthContext:
    """Enforce constant-time X-CSRF-Token verification on mutating requests."""
    if request.method.upper() in MUTATING_METHODS:
        header_token = request.headers.get("X-CSRF-Token")
        if not header_token:
            raise AuthError(403, "CSRF_INVALID", "Missing X-CSRF-Token header.")
        header_hash = sha256_hex(header_token)
        if not constant_time_equals(header_hash, auth_ctx.session.csrf_token_hash):
            raise AuthError(403, "CSRF_INVALID", "Invalid X-CSRF-Token header.")
    return auth_ctx


def require_roles(*allowed_roles: str) -> Callable[..., AuthContext]:
    """Enforce explicit RBAC membership without implicit Admin->Reviewer elevation."""
    allowed_set = frozenset(allowed_roles)

    def _checker(auth_ctx: AuthContext = Depends(get_current_user)) -> AuthContext:
        if not auth_ctx.roles.intersection(allowed_set):
            raise AuthError(
                403,
                "INSUFFICIENT_ROLE",
                f"Requires one of roles: {', '.join(sorted(allowed_set))}.",
                details={"required_roles": sorted(allowed_set)},
            )
        return auth_ctx

    return _checker


def require_roles_with_csrf(*allowed_roles: str) -> Callable[..., AuthContext]:
    """Enforce both valid CSRF token and explicit RBAC membership for mutating routes."""
    allowed_set = frozenset(allowed_roles)

    def _checker(auth_ctx: AuthContext = Depends(verify_csrf)) -> AuthContext:
        if not auth_ctx.roles.intersection(allowed_set):
            raise AuthError(
                403,
                "INSUFFICIENT_ROLE",
                f"Requires one of roles: {', '.join(sorted(allowed_set))}.",
                details={"required_roles": sorted(allowed_set)},
            )
        return auth_ctx

    return _checker


def ensure_not_self_approval(*, uploaded_by: int, actor_user_id: int) -> None:
    """Enforce strict separation of duties even if a user holds both Uploader and Reviewer roles."""
    if uploaded_by == actor_user_id:
        raise AuthError(
            403,
            "SELF_APPROVAL_FORBIDDEN",
            "An uploader cannot approve, reject, correct, or override their own uploaded invoice.",
        )


def can_view_invoice_record(auth_ctx: AuthContext, *, uploaded_by: int) -> bool:
    """Reviewer and Admin can view all invoice records; Uploader can view only own submissions."""
    if "Reviewer" in auth_ctx.roles or "Admin" in auth_ctx.roles:
        return True
    if "Uploader" in auth_ctx.roles:
        return uploaded_by == auth_ctx.user.id
    return False


def can_perform_reviewer_action(auth_ctx: AuthContext, *, uploaded_by: int) -> bool:
    """Only explicit Reviewer (not Uploader of the invoice, and not Admin-only) can review/approve."""
    if "Reviewer" not in auth_ctx.roles:
        return False
    return uploaded_by != auth_ctx.user.id


def can_view_all_audit_logs(auth_ctx: AuthContext) -> bool:
    """Only Admin can query the global audit log."""
    return "Admin" in auth_ctx.roles
