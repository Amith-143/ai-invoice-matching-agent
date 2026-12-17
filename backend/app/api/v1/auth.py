"""Cookie-based authentication, employee portal registration, and protected Admin setup endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_app_settings, get_db, verify_csrf
from app.auth.service import (
    AuthContext,
    AuthError,
    SESSION_COOKIE_NAME,
    get_setup_status,
    is_admin_initialized,
    login_user,
    logout_user,
    register_employee,
    resolve_session,
    revoke_session_by_raw_cookie,
    setup_initial_admin,
)
from app.core.config import Settings
from app.schemas.auth import (
    AuthMeResponse,
    EmployeeRegistrationRequest,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    ProtectedAdminSetupRequest,
    SetupStatusResponse,
    UserProfile,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _to_user_profile(ctx: AuthContext) -> UserProfile:
    return UserProfile(
        id=ctx.user.id,
        full_name=ctx.user.full_name,
        username=ctx.user.username,
        email=ctx.user.email,
        roles=sorted(ctx.roles),
    )


def _set_session_cookie(response: Response, settings: Settings, raw_session_token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session_token,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
        max_age=settings.SESSION_TTL_MINUTES * 60,
        path="/",
    )


def _build_login_response(
    response: Response,
    settings: Settings,
    auth_ctx: AuthContext,
    raw_session_token: str,
) -> LoginResponse:
    _set_session_cookie(response, settings, raw_session_token)
    return LoginResponse(
        user=_to_user_profile(auth_ctx),
        csrf_token=auth_ctx.csrf_token,
        expires_at=auth_ctx.session.expires_at,
    )


@router.get("/setup-status", response_model=SetupStatusResponse)
@router.get("/admin/setup-status", response_model=SetupStatusResponse)
def auth_setup_status(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> SetupStatusResponse:
    """Return protected Admin initialization status without exposing user lists or secrets."""
    return get_setup_status(db, settings)


@router.post("/admin/setup", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
@router.post("/setup", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def auth_setup_initial_admin(
    payload: ProtectedAdminSetupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LoginResponse:
    """Initialize the single designated Administrator account after verifying bootstrap secret."""
    auth_ctx, raw_session_token = setup_initial_admin(
        db,
        settings,
        payload=payload,
        user_agent=request.headers.get("User-Agent"),
    )
    return _build_login_response(response, settings, auth_ctx, raw_session_token)


@router.post("/uploader/register", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def auth_register_uploader(
    payload: EmployeeRegistrationRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LoginResponse:
    """Self-register a new Invoice Uploader employee; role Uploader is fixed server-side."""
    revoke_session_by_raw_cookie(db, request.cookies.get(SESSION_COOKIE_NAME))
    auth_ctx, raw_session_token = register_employee(
        db,
        settings,
        payload=payload,
        assigned_role_name="Uploader",
        user_agent=request.headers.get("User-Agent"),
    )
    return _build_login_response(response, settings, auth_ctx, raw_session_token)


@router.post("/receiver/register", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def auth_register_receiver(
    payload: EmployeeRegistrationRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LoginResponse:
    """Self-register a new Goods Receiver employee; role Receiver is fixed server-side."""
    revoke_session_by_raw_cookie(db, request.cookies.get(SESSION_COOKIE_NAME))
    auth_ctx, raw_session_token = register_employee(
        db,
        settings,
        payload=payload,
        assigned_role_name="Receiver",
        user_agent=request.headers.get("User-Agent"),
    )
    return _build_login_response(response, settings, auth_ctx, raw_session_token)


@router.post("/login", response_model=LoginResponse)
def auth_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LoginResponse:
    """Authenticate user credentials, verify portal access if given, and issue HTTP-only cookie."""
    revoke_session_by_raw_cookie(db, request.cookies.get(SESSION_COOKIE_NAME))
    auth_ctx, raw_session_token = login_user(
        db,
        settings,
        username=payload.username,
        password=payload.password,
        portal=payload.portal,
        user_agent=request.headers.get("User-Agent"),
    )
    return _build_login_response(response, settings, auth_ctx, raw_session_token)


@router.post("/logout", response_model=LogoutResponse)
def auth_logout(
    response: Response,
    auth_ctx: AuthContext = Depends(verify_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LogoutResponse:
    """Revoke server session, append audit event, and clear HTTP-only session cookie."""
    logout_user(db, auth_ctx)
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
        path="/",
    )
    return LogoutResponse(logged_out=True)


@router.get("/me", response_model=AuthMeResponse)
def auth_me(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AuthMeResponse:
    """Return authenticated user profile, or 401 with admin initialization status."""
    raw_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    try:
        auth_ctx = resolve_session(db, settings, raw_cookie)
    except AuthError as exc:
        if exc.status_code == 401:
            exc.details = {**(exc.details or {}), "setup_required": not is_admin_initialized(db)}
        raise
    return AuthMeResponse(
        user=_to_user_profile(auth_ctx),
        csrf_token=auth_ctx.csrf_token,
        expires_at=auth_ctx.session.expires_at,
    )
