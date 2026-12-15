"""Server-managed session authentication, initial setup, and admin user-provisioning service."""

from __future__ import annotations

from datetime import timedelta
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.security import (
    derive_csrf_token,
    generate_opaque_token,
    hash_password,
    sha256_hex,
    verify_password,
)
from app.db.base import utc_now
from app.db.models.auth import Role, User, UserRole, UserSession
from app.lifecycle.audit_service import append_audit_event
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminUserListResponse,
    AdminUserSummary,
    InitialAdminSetupRequest,
)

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


def _require_csrf_secret(settings: Settings) -> str:
    csrf_secret = settings.CSRF_SECRET.get_secret_value()
    if not csrf_secret or csrf_secret.startswith("CHANGE_ME"):
        raise RuntimeError("CSRF_SECRET must be configured with a non-placeholder secret.")
    return csrf_secret


def _require_admin_role(auth_ctx: AuthContext) -> None:
    if "Admin" not in auth_ctx.roles:
        raise AuthError(
            403,
            "INSUFFICIENT_ROLE",
            "Requires one of roles: Admin.",
            details={"required_roles": ["Admin"]},
        )


def _to_admin_user_summary(user: User) -> AdminUserSummary:
    return AdminUserSummary(
        id=user.id,
        full_name=user.full_name,
        username=user.username,
        email=user.email,
        roles=sorted(_extract_user_roles(user)),
        is_active=bool(user.is_active),
        created_at=user.created_at,
    )


def _issue_user_session(
    db: Session,
    settings: Settings,
    *,
    user: User,
    roles: frozenset[str],
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Create a server-side session, append USER_LOGIN audit event, commit, and return AuthContext."""
    csrf_secret = _require_csrf_secret(settings)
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


def is_setup_required(db: Session) -> bool:
    """Return True only when the users table currently contains zero accounts."""
    return db.execute(select(User.id).limit(1)).scalar_one_or_none() is None


def setup_initial_admin(
    db: Session,
    settings: Settings,
    *,
    payload: InitialAdminSetupRequest,
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Atomically create the very first Admin account when users is empty and start its session."""
    _require_csrf_secret(settings)

    # Serialize concurrent bootstrap attempts on the pre-seeded Admin role row to avoid
    # InnoDB empty-table gap-lock deadlocks while guaranteeing at most one initial Admin.
    admin_role = db.execute(
        select(Role).where(Role.name == "Admin").with_for_update()
    ).scalar_one_or_none()
    if admin_role is None:
        raise RuntimeError("Fixed role 'Admin' is missing from roles table.")

    # Locking current read sees committed rows from any winning concurrent setup transaction.
    existing_user_id = db.execute(
        select(User.id).limit(1).with_for_update()
    ).scalar_one_or_none()
    if existing_user_id is not None:
        db.rollback()
        raise AuthError(
            403,
            "SETUP_ALREADY_COMPLETED",
            "Initial administrator setup has already been completed. Please sign in.",
        )

    password_hash = hash_password(payload.password)
    user = User(
        full_name=payload.full_name,
        username=payload.username,
        email=payload.email,
        password_hash=password_hash,
        is_active=True,
    )
    db.add(user)
    db.flush()

    db.add(
        UserRole(
            user_id=user.id,
            role_id=admin_role.id,
            assigned_by=None,
        )
    )
    db.flush()

    append_audit_event(
        db,
        action="USER_BOOTSTRAP_ADMIN_CREATED",
        entity_type="user",
        entity_id=str(user.id),
        actor_id=user.id,
        actor_role_snapshot="Admin",
        after_json={
            "full_name": user.full_name,
            "username": user.username,
            "email": user.email,
            "roles": ["Admin"],
        },
    )

    try:
        return _issue_user_session(
            db,
            settings,
            user=user,
            roles=frozenset({"Admin"}),
            user_agent=user_agent,
        )
    except IntegrityError as exc:
        db.rollback()
        raise AuthError(
            403,
            "SETUP_ALREADY_COMPLETED",
            "Initial administrator setup has already been completed. Please sign in.",
        ) from exc


def list_users_for_admin(db: Session, *, auth_ctx: AuthContext) -> AdminUserListResponse:
    """List provisioned user accounts for an authenticated Admin (never exposing hashes)."""
    _require_admin_role(auth_ctx)
    users = (
        db.execute(
            select(User)
            .options(selectinload(User.roles).selectinload(UserRole.role))
            .order_by(User.id.asc())
        )
        .scalars()
        .all()
    )
    items = [_to_admin_user_summary(u) for u in users]
    return AdminUserListResponse(items=items, total=len(items))


def create_user_by_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    payload: AdminCreateUserRequest,
) -> AdminUserSummary:
    """Provision a new user account with explicitly Admin-assigned roles."""
    _require_admin_role(auth_ctx)

    existing = db.execute(
        select(User).where(
            or_(User.username == payload.username, User.email == payload.email)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.username.lower() == payload.username.lower():
            raise AuthError(409, "USER_ALREADY_EXISTS", "Username is already registered.")
        raise AuthError(409, "USER_ALREADY_EXISTS", "Email address is already registered.")

    requested_roles = list(dict.fromkeys(payload.roles))
    role_rows = (
        db.execute(select(Role).where(Role.name.in_(requested_roles)))
        .scalars()
        .all()
    )
    roles_by_name = {r.name: r for r in role_rows}
    if len(roles_by_name) != len(requested_roles):
        missing = sorted(set(requested_roles) - set(roles_by_name.keys()))
        raise AuthError(
            400,
            "INVALID_ROLE",
            f"Unknown role(s): {', '.join(missing)}.",
        )

    user = User(
        full_name=payload.full_name,
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    for role_name in requested_roles:
        db.add(
            UserRole(
                user_id=user.id,
                role_id=roles_by_name[role_name].id,
                assigned_by=auth_ctx.user.id,
            )
        )
    db.flush()

    append_audit_event(
        db,
        action="ADMIN_USER_CREATED",
        entity_type="user",
        entity_id=str(user.id),
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "NONE",
        after_json={
            "full_name": user.full_name,
            "username": user.username,
            "email": user.email,
            "roles": sorted(requested_roles),
        },
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AuthError(
            409,
            "USER_ALREADY_EXISTS",
            "Username or email address is already registered.",
        ) from exc

    created = db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.id == user.id)
    ).scalar_one()
    return _to_admin_user_summary(created)


def login_user(
    db: Session,
    settings: Settings,
    *,
    username: str,
    password: str,
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Verify credentials, create a server-side session, and return (AuthContext, raw_session_cookie)."""
    _require_csrf_secret(settings)

    user = db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.username == username)
    ).scalar_one_or_none()

    if user is None or not verify_password(password, user.password_hash):
        raise AuthError(401, "INVALID_CREDENTIALS", "Invalid username or password.")
    if not user.is_active:
        raise AuthError(403, "ACCOUNT_DISABLED", "User account is disabled.")

    roles = _extract_user_roles(user)
    return _issue_user_session(db, settings, user=user, roles=roles, user_agent=user_agent)


def resolve_session(db: Session, settings: Settings, raw_session_cookie: Optional[str]) -> AuthContext:
    """Resolve and validate an active server-managed session from an HTTP-only cookie."""
    if not raw_session_cookie:
        raise AuthError(401, "UNAUTHENTICATED", "Authentication session cookie is missing.")

    csrf_secret = _require_csrf_secret(settings)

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
