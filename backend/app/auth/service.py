"""Server-managed session authentication, portal registration, protected Admin setup, and RBAC provisioning."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal, Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.security import (
    constant_time_equals,
    derive_csrf_token,
    generate_opaque_token,
    hash_password,
    sha256_hex,
    verify_password,
)
from app.db.base import utc_now
from app.db.models.audit import AuditEvent
from app.db.models.auth import ROLE_NAMES, Role, SystemConfig, User, UserRole, UserSession
from app.db.models.invoices import Invoice
from app.db.models.masters import DeliveryNote, PurchaseOrder
from app.lifecycle.audit_service import append_audit_event
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminSystemOverviewResponse,
    AdminUserListResponse,
    AdminUserSummary,
    EmployeeRegistrationRequest,
    ProtectedAdminSetupRequest,
    SetupStatusResponse,
    SystemConfigEntryDto,
)

SESSION_COOKIE_NAME = "session_id"

PORTAL_REQUIRED_ROLE = {
    "uploader": "Uploader",
    "receiver": "Receiver",
    "reviewer": "Reviewer",
    "admin": "Admin",
}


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


def _is_non_placeholder(value: str) -> bool:
    cleaned = value.strip()
    return bool(cleaned) and not cleaned.startswith("CHANGE_ME")


def is_admin_bootstrap_configured(settings: Settings) -> bool:
    """Return True when local bootstrap secret and designated Admin username/email are configured."""
    return (
        _is_non_placeholder(settings.ADMIN_BOOTSTRAP_SECRET.get_secret_value())
        and _is_non_placeholder(settings.DESIGNATED_ADMIN_FULL_NAME)
        and _is_non_placeholder(settings.DESIGNATED_ADMIN_USERNAME)
        and _is_non_placeholder(settings.DESIGNATED_ADMIN_EMAIL)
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


def _ensure_unique_username_and_email(db: Session, *, username: str, email: str) -> None:
    existing = db.execute(
        select(User).where(or_(User.username == username, User.email == email))
    ).scalar_one_or_none()
    if existing is not None:
        if existing.username.lower() == username.lower():
            raise AuthError(409, "USER_ALREADY_EXISTS", "Username is already registered.")
        raise AuthError(409, "USER_ALREADY_EXISTS", "Email address is already registered.")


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


def is_admin_initialized(db: Session) -> bool:
    """Return True if the single designated Administrator account has already been initialized."""
    row = db.execute(
        select(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.name == "Admin")
        .limit(1)
    ).scalar_one_or_none()
    return row is not None


def get_setup_status(db: Session, settings: Settings) -> SetupStatusResponse:
    """Return non-sensitive initialization status for protected Admin bootstrap."""
    initialized = is_admin_initialized(db)
    return SetupStatusResponse(
        setup_required=not initialized,
        admin_initialized=initialized,
        designated_admin_name=settings.DESIGNATED_ADMIN_FULL_NAME.strip() or "Amith Ratna",
        bootstrap_configured=is_admin_bootstrap_configured(settings),
    )


def register_employee(
    db: Session,
    settings: Settings,
    *,
    payload: EmployeeRegistrationRequest,
    assigned_role_name: Literal["Uploader", "Receiver"],
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Self-register an Uploader or Receiver employee and start a secure cookie session."""
    if assigned_role_name not in ("Uploader", "Receiver"):
        raise AuthError(403, "ROLE_SELF_REGISTRATION_FORBIDDEN", "Selected role cannot be self-registered.")

    _require_csrf_secret(settings)
    _ensure_unique_username_and_email(db, username=payload.username, email=payload.email)

    role_row = db.execute(select(Role).where(Role.name == assigned_role_name)).scalar_one_or_none()
    if role_row is None:
        raise RuntimeError(f"Fixed role '{assigned_role_name}' is missing from roles table.")

    user = User(
        full_name=payload.full_name,
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    db.add(
        UserRole(
            user_id=user.id,
            role_id=role_row.id,
            assigned_by=None,
        )
    )
    db.flush()

    append_audit_event(
        db,
        action="EMPLOYEE_SELF_REGISTERED",
        entity_type="user",
        entity_id=str(user.id),
        actor_id=user.id,
        actor_role_snapshot=assigned_role_name,
        after_json={
            "full_name": user.full_name,
            "username": user.username,
            "email": user.email,
            "roles": [assigned_role_name],
        },
    )

    try:
        return _issue_user_session(
            db,
            settings,
            user=user,
            roles=frozenset({assigned_role_name}),
            user_agent=user_agent,
        )
    except IntegrityError as exc:
        db.rollback()
        raise AuthError(
            409,
            "USER_ALREADY_EXISTS",
            "Username or email address is already registered.",
        ) from exc


def setup_initial_admin(
    db: Session,
    settings: Settings,
    *,
    payload: ProtectedAdminSetupRequest,
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Atomically initialize the single designated Admin account after verifying local secret & identity."""
    _require_csrf_secret(settings)

    if not is_admin_bootstrap_configured(settings):
        raise AuthError(
            403,
            "ADMIN_BOOTSTRAP_DISABLED",
            "Protected Admin initialization requires local ADMIN_BOOTSTRAP_SECRET and designated Admin username/email configuration.",
        )

    expected_secret = settings.ADMIN_BOOTSTRAP_SECRET.get_secret_value()
    if not constant_time_equals(payload.bootstrap_secret, expected_secret):
        raise AuthError(
            403,
            "INVALID_BOOTSTRAP_SECRET",
            "Invalid administrator bootstrap secret.",
        )

    expected_full_name = " ".join(settings.DESIGNATED_ADMIN_FULL_NAME.strip().split()).casefold()
    expected_username = settings.DESIGNATED_ADMIN_USERNAME.strip()
    expected_email = settings.DESIGNATED_ADMIN_EMAIL.strip().lower()
    if (
        payload.full_name.casefold() != expected_full_name
        or payload.username != expected_username
        or payload.email != expected_email
    ):
        raise AuthError(
            403,
            "DESIGNATED_ADMIN_MISMATCH",
            "Administrator initialization is restricted strictly to the designated owner identity.",
        )

    # Serialize concurrent initialization attempts on the pre-seeded Admin role row.
    admin_role = db.execute(
        select(Role).where(Role.name == "Admin").with_for_update()
    ).scalar_one_or_none()
    if admin_role is None:
        raise RuntimeError("Fixed role 'Admin' is missing from roles table.")

    existing_admin_user_id = db.execute(
        select(UserRole.user_id).where(UserRole.role_id == admin_role.id).limit(1).with_for_update()
    ).scalar_one_or_none()
    if existing_admin_user_id is not None:
        db.rollback()
        raise AuthError(
            403,
            "SETUP_ALREADY_COMPLETED",
            "The designated Administrator account has already been initialized. Please sign in.",
        )

    _ensure_unique_username_and_email(db, username=payload.username, email=payload.email)

    user = User(
        full_name=payload.full_name,
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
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
            "The designated Administrator account has already been initialized. Please sign in.",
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
    """Provision a new employee account (Uploader, Receiver, Reviewer only) with Admin audit trail."""
    _require_admin_role(auth_ctx)
    _ensure_unique_username_and_email(db, username=payload.username, email=payload.email)

    requested_roles = list(dict.fromkeys(payload.roles))
    if "Admin" in requested_roles:
        raise AuthError(
            403,
            "ADMIN_PROVISIONING_FORBIDDEN",
            "Additional Administrator accounts cannot be created.",
        )

    role_rows = db.execute(select(Role).where(Role.name.in_(requested_roles))).scalars().all()
    roles_by_name = {r.name: r for r in role_rows}
    if len(roles_by_name) != len(requested_roles):
        missing = sorted(set(requested_roles) - set(roles_by_name.keys()))
        raise AuthError(400, "INVALID_ROLE", f"Unknown role(s): {', '.join(missing)}.")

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


def update_user_status_by_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    user_id: int,
    is_active: bool,
) -> AdminUserSummary:
    """Activate or deactivate an employee account; never allows disabling self or designated Admin."""
    _require_admin_role(auth_ctx)
    target = db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.id == user_id)
    ).scalar_one_or_none()
    if target is None:
        raise AuthError(404, "USER_NOT_FOUND", f"User #{user_id} was not found.")

    target_roles = _extract_user_roles(target)
    if target.id == auth_ctx.user.id and not is_active:
        raise AuthError(400, "CANNOT_DISABLE_SELF", "You cannot deactivate your own Administrator account.")
    if "Admin" in target_roles and not is_active:
        raise AuthError(403, "CANNOT_DISABLE_ADMIN", "The designated Administrator account cannot be deactivated.")

    before_active = bool(target.is_active)
    target.is_active = is_active
    now = utc_now()
    if not is_active:
        db.execute(
            update(UserSession)
            .where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    append_audit_event(
        db,
        action="ADMIN_USER_STATUS_UPDATED",
        entity_type="user",
        entity_id=str(target.id),
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "NONE",
        before_json={"username": target.username, "is_active": before_active},
        after_json={"username": target.username, "is_active": is_active},
    )
    db.commit()
    db.refresh(target)
    return _to_admin_user_summary(target)


def get_admin_system_overview(db: Session, *, auth_ctx: AuthContext) -> AdminSystemOverviewResponse:
    """Return read-only operational counts and system_config defaults for Admin monitoring."""
    _require_admin_role(auth_ctx)

    users = db.execute(
        select(User).options(selectinload(User.roles).selectinload(UserRole.role))
    ).scalars().all()
    users_by_role = {role: 0 for role in ROLE_NAMES}
    active_users = 0
    disabled_users = 0
    for u in users:
        if u.is_active:
            active_users += 1
        else:
            disabled_users += 1
        for role_name in _extract_user_roles(u):
            users_by_role[role_name] = users_by_role.get(role_name, 0) + 1

    inv_counts = db.execute(
        select(Invoice.status, func.count(Invoice.id)).group_by(Invoice.status)
    ).all()
    invoices_by_status = {str(status): int(cnt) for status, cnt in inv_counts}
    total_invoices = sum(invoices_by_status.values())

    total_pos = int(db.execute(select(func.count(PurchaseOrder.id))).scalar() or 0)
    total_grns = int(db.execute(select(func.count(DeliveryNote.id))).scalar() or 0)
    total_audit = int(db.execute(select(func.count(AuditEvent.id))).scalar() or 0)

    cfg_rows = db.execute(
        select(SystemConfig).order_by(SystemConfig.config_key.asc())
    ).scalars().all()

    return AdminSystemOverviewResponse(
        total_users=len(users),
        active_users=active_users,
        disabled_users=disabled_users,
        users_by_role=users_by_role,
        total_invoices=total_invoices,
        invoices_by_status=invoices_by_status,
        total_purchase_orders=total_pos,
        total_grns=total_grns,
        total_audit_events=total_audit,
        system_config=[
            SystemConfigEntryDto(
                config_key=c.config_key,
                config_value=c.config_value,
                value_type=c.value_type,
                description=c.description,
            )
            for c in cfg_rows
        ],
    )


def login_user(
    db: Session,
    settings: Settings,
    *,
    username: str,
    password: str,
    portal: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> tuple[AuthContext, str]:
    """Verify credentials, enforce optional portal role match, and create a server-side session."""
    _require_csrf_secret(settings)

    user = db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.username == username.strip())
    ).scalar_one_or_none()

    if user is None or not verify_password(password, user.password_hash):
        raise AuthError(401, "INVALID_CREDENTIALS", "Invalid username or password.")
    if not user.is_active:
        raise AuthError(403, "ACCOUNT_DISABLED", "User account is disabled.")

    roles = _extract_user_roles(user)
    if portal is not None:
        required_role = PORTAL_REQUIRED_ROLE.get(portal)
        if required_role is None:
            raise AuthError(
                400,
                "INVALID_PORTAL",
                f"Unknown authentication portal: {portal!r}.",
            )
        if required_role not in roles:
            raise AuthError(
                403,
                "PORTAL_ROLE_MISMATCH",
                f"This account does not have access to the {required_role} portal. Sign in through your assigned portal.",
                details={"required_role": required_role, "portal": portal},
            )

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


def revoke_session_by_raw_cookie(db: Session, raw_session_cookie: Optional[str]) -> None:
    """Best-effort revocation of an existing session token when overwritten by a new login."""
    if not raw_session_cookie:
        return
    token_hash = sha256_hex(raw_session_cookie)
    now = utc_now()
    db.execute(
        update(UserSession)
        .where(UserSession.id == token_hash, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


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
