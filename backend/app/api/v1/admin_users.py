"""Admin-only user provisioning, status toggling, and system monitoring endpoints (/api/v1/admin/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_db, require_roles, require_roles_with_csrf
from app.auth.service import (
    AuthContext,
    create_user_by_admin,
    get_admin_system_overview,
    list_users_for_admin,
    update_user_status_by_admin,
)
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminSystemOverviewResponse,
    AdminUserListResponse,
    AdminUserStatusUpdateRequest,
    AdminUserSummary,
)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=AdminUserListResponse)
def list_provisioned_users(
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> AdminUserListResponse:
    """List user accounts for authorized Admin oversight (never returns password hashes)."""
    return list_users_for_admin(db, auth_ctx=auth_ctx)


@router.post("/users", response_model=AdminUserSummary, status_code=status.HTTP_201_CREATED)
def provision_user_account(
    payload: AdminCreateUserRequest,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> AdminUserSummary:
    """Provision a new employee account (Uploader, Receiver, or Reviewer) with explicit Admin role."""
    return create_user_by_admin(db, auth_ctx=auth_ctx, payload=payload)


@router.patch("/users/{user_id}/status", response_model=AdminUserSummary)
def toggle_user_status(
    payload: AdminUserStatusUpdateRequest,
    user_id: int = Path(..., ge=1),
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> AdminUserSummary:
    """Activate or deactivate an employee account (never permits disabling self or Admin)."""
    return update_user_status_by_admin(
        db,
        auth_ctx=auth_ctx,
        user_id=user_id,
        is_active=payload.is_active,
    )


@router.get("/overview", response_model=AdminSystemOverviewResponse)
def admin_system_overview(
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> AdminSystemOverviewResponse:
    """Return read-only user, invoice, GRN, audit, and system configuration overview."""
    return get_admin_system_overview(db, auth_ctx=auth_ctx)
