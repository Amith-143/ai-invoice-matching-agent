"""Server-managed session authentication and CSRF derivation service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.security import derive_csrf_token, generate_opaque_token, sha256_hex, verify_password
from app.db.base import utc_now
from app.db.models.auth import User, UserRole, UserSession
from app.lifecycle.audit_service import append_audit_event

SESSION_COOKIE_NAME = "session_id"


class AuthError(Exception):
    """Structured authentication or authorization failure mapped to ErrorEnvelope."""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        details: Optional[dict] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class AuthContext:
    user: User
    roles: frozenset[str]
    session: UserSession
    csrf_token: str


def _extract_user_roles(user: User) -> frozenset[str]:
    return frozenset(ur.role.name for ur in user.roles if ur.role is not None)


def login_user(
    db: Session,
    settings: Settings,
    *,
    username: str,
    password: str,
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Verify credentials, create a server-side session, and return (AuthContext, raw_session_cookie)."""
    csrf_secret = settings.CSRF_SECRET.get_secret_value()
    if not csrf_secret or csrf_secret.startswith("CHANGE_ME"):
        raise RuntimeError("CSRF_SECRET must be configured with a non-placeholder secret before login.")

    user = db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.username == username)
    ).scalar_one_or_none()

    if user is None or not verify_password(password, user.password_hash):
        raise AuthError(401, "INVALID_CREDENTIALS", "Invalid username or password.")
    if not user.is_active:
        raise AuthError(403, "ACCOUNT_DISABLED", "User account is disabled.")

    raw_session_token = generate_opaque_token(32)
    session_id_hash = sha256_hex(raw_session_token)
    csrf_token = derive_csrf_token(session_id_hash, csrf_secret)
    csrf_token_hash = sha256_hex(csrf_token)

    now = utc_now()
    expires_at = now + timedelta(minutes=settings.SESSION_TTL_MINUTES)

    session = UserSession(
        id=session_id_hash,
        user_id=user.id,
        csrf_token_hash=csrf_token_hash,
        created_at=now,
        expires_at=expires_at,
        revoked_at=None,
        last_seen_at=now,
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(session)
    db.flush()

    roles = _extract_user_roles(user)
    append_audit_event(
        db,
        action="USER_LOGIN",
        entity_type="user_session",
        entity_id=str(user.id),
        actor_id=user.id,
        actor_role_snapshot=",".join(sorted(roles)) or "NONE",
        after_json={"username": user.username, "expires_at": expires_at.isoformat()},
    )
    db.commit()

    return AuthContext(user=user, roles=roles, session=session, csrf_token=csrf_token), raw_session_token


def resolve_session(db: Session, settings: Settings, raw_session_cookie: Optional[str]) -> AuthContext:
    """Resolve and validate an active server-managed session from an HTTP-only cookie."""
    if not raw_session_cookie:
        raise AuthError(401, "UNAUTHENTICATED", "Authentication session cookie is missing.")

    csrf_secret = settings.CSRF_SECRET.get_secret_value()
    if not csrf_secret or csrf_secret.startswith("CHANGE_ME"):
        raise RuntimeError("CSRF_SECRET must be configured with a non-placeholder secret.")

    session_id_hash = sha256_hex(raw_session_cookie)
    session = db.execute(
        select(UserSession)
        .options(
            selectinload(UserSession.user).selectinload(User.roles).selectinload(UserRole.role)
        )
        .where(UserSession.id == session_id_hash)
    ).scalar_one_or_none()

    now = utc_now()
    if session is None or session.revoked_at is not None or session.expires_at <= now:
        raise AuthError(401, "UNAUTHENTICATED", "Session is invalid, expired, or revoked.")

    user = session.user
    if user is None or not user.is_active:
        raise AuthError(403, "ACCOUNT_DISABLED", "User account is disabled.")

    if (now - session.last_seen_at).total_seconds() >= 60:
        session.last_seen_at = now
        db.commit()

    roles = _extract_user_roles(user)
    csrf_token = derive_csrf_token(session.id, csrf_secret)
    return AuthContext(user=user, roles=roles, session=session, csrf_token=csrf_token)


def logout_user(db: Session, auth_ctx: AuthContext) -> None:
    """Revoke the current server session and log USER_LOGOUT."""
    now = utc_now()
    auth_ctx.session.revoked_at = now
    append_audit_event(
        db,
        action="USER_LOGOUT",
        entity_type="user_session",
        entity_id=str(auth_ctx.user.id),
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "NONE",
        after_json={"revoked_at": now.isoformat()},
    )
    db.commit()