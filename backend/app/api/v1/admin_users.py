"""Admin-only user provisioning endpoints (/api/v1/admin/users)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_db, require_roles, require_roles_with_csrf
from app.auth.service import AuthContext, create_user_by_admin, list_users_for_admin
from app.schemas.auth import AdminCreateUserRequest, AdminUserListResponse, AdminUserSummary

router = APIRouter(prefix="/admin/users", tags=["admin-users"])


@router.get("", response_model=AdminUserListResponse)
def list_provisioned_users(
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> AdminUserListResponse:
    """List user accounts for authorized Admin oversight (never returns password hashes)."""
    return list_users_for_admin(db, auth_ctx=auth_ctx)


@router.post("", response_model=AdminUserSummary, status_code=status.HTTP_201_CREATED)
def provision_user_account(
    payload: AdminCreateUserRequest,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> AdminUserSummary:
    """Provision a new user account with explicit Admin-assigned roles."""
    return create_user_by_admin(db, auth_ctx=auth_ctx, payload=payload)
