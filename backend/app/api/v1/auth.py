"""Cookie-based authentication, first-time setup status, and initial Admin setup endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_app_settings, get_db, verify_csrf
from app.auth.service import (
    AuthContext,
    AuthError,
    SESSION_COOKIE_NAME,
    is_setup_required,
    login_user,
    logout_user,
    resolve_session,
    setup_initial_admin,
)
from app.core.config import Settings
from app.schemas.auth import (
    AuthMeResponse,
    InitialAdminSetupRequest,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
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


@router.get("/setup-status", response_model=SetupStatusResponse)
def auth_setup_status(db: Session = Depends(get_db)) -> SetupStatusResponse:
    """Return whether initial Admin setup is required because zero users exist."""
    return SetupStatusResponse(setup_required=is_setup_required(db))


@router.post("/setup", response_model=LoginResponse, status_code=status.HTTP_201_CREATED)
def auth_setup_initial_admin(
    payload: InitialAdminSetupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LoginResponse:
    """Create the very first Admin account when users is empty and start an authenticated session."""
    user_agent = request.headers.get("User-Agent")
    auth_ctx, raw_session_token = setup_initial_admin(
        db,
        settings,
        payload=payload,
        user_agent=user_agent,
    )
    _set_session_cookie(response, settings, raw_session_token)
    return LoginResponse(
        user=_to_user_profile(auth_ctx),
        csrf_token=auth_ctx.csrf_token,
        expires_at=auth_ctx.session.expires_at,
    )


@router.post("/login", response_model=LoginResponse)
def auth_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> LoginResponse:
    """Authenticate user credentials, issue HTTP-only session cookie, and return memory-only CSRF token."""
    user_agent = request.headers.get("User-Agent")
    auth_ctx, raw_session_token = login_user(
        db,
        settings,
        username=payload.username,
        password=payload.password,
        user_agent=user_agent,
    )
    _set_session_cookie(response, settings, raw_session_token)
    return LoginResponse(
        user=_to_user_profile(auth_ctx),
        csrf_token=auth_ctx.csrf_token,
        expires_at=auth_ctx.session.expires_at,
    )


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
    """Return authenticated user profile, or 401 with backend-confirmed setup_required flag."""
    raw_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    try:
        auth_ctx = resolve_session(db, settings, raw_cookie)
    except AuthError as exc:
        if exc.status_code == 401:
            exc.details = {**(exc.details or {}), "setup_required": is_setup_required(db)}
        raise
    return AuthMeResponse(
        user=_to_user_profile(auth_ctx),
        csrf_token=auth_ctx.csrf_token,
        expires_at=auth_ctx.session.expires_at,
    )
