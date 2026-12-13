"""Admin-only global audit trail query endpoint (/api/v1/audit)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.dependencies import get_db, require_roles
from app.auth.service import AuthContext
from app.lifecycle import invoice_service
from app.schemas.invoice_api import AuditLogListResponse

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=AuditLogListResponse)
def query_global_audit_logs(
    invoice_id: Optional[int] = Query(default=None, ge=1),
    action: Optional[str] = Query(default=None, max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """Query global hash-chained audit logs (explicit Admin role required)."""
    return invoice_service.get_global_audit_logs(
        db,
        auth_ctx=auth_ctx,
        invoice_id=invoice_id,
        action=action,
        page=page,
        page_size=page_size,
    )
