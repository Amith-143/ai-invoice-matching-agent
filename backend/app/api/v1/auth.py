"""Cookie-based authentication endpoints: /auth/login, /auth/logout, /auth/me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import get_app_settings, get_current_user, get_db, verify_csrf
from app.auth.service import AuthContext, SESSION_COOKIE_NAME, login_user, logout_user
from app.core.config import Settings
from app.schemas.auth import AuthMeResponse, LoginRequest, LoginResponse, LogoutResponse, UserProfile

router = APIRouter(prefix="/auth", tags=["auth"])


def _to_user_profile(ctx: AuthContext) -> UserProfile:
    return UserProfile(
        id=ctx.user.id,
        username=ctx.user.username,
        email=ctx.user.email,
        roles=sorted(ctx.roles),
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
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_session_token,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
        max_age=settings.SESSION_TTL_MINUTES * 60,
        path="/",
    )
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
def auth_me(auth_ctx: AuthContext = Depends(get_current_user)) -> AuthMeResponse:
    """Return authenticated user profile, roles, and active session CSRF token."""
    return AuthMeResponse(
        user=_to_user_profile(auth_ctx),
        csrf_token=auth_ctx.csrf_token,
        expires_at=auth_ctx.session.expires_at,
    )
