"""Admin-only Vendor and Purchase Order management endpoints (/api/v1/admin/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_db, require_roles, require_roles_with_csrf
from app.auth.service import AuthContext
from app.lifecycle import po_service
from app.schemas.admin_po import (
    AdminAssignReceiverRequest,
    AdminPoCreateRequest,
    AdminPoDetailResponse,
    AdminPoListResponse,
    AdminPoStatusUpdateRequest,
    CreateVendorRequest,
    VendorListResponse,
    VendorSummaryDto,
)

router = APIRouter(prefix="/admin", tags=["admin-po"])


@router.get("/vendors", response_model=VendorListResponse)
def list_vendors(
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> VendorListResponse:
    """List suppliers for Purchase Order creation."""
    return po_service.list_vendors_for_admin(db, auth_ctx=auth_ctx)


@router.post("/vendors", response_model=VendorSummaryDto, status_code=status.HTTP_201_CREATED)
def create_vendor(
    payload: CreateVendorRequest,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> VendorSummaryDto:
    """Create a verified supplier master record."""
    return po_service.create_vendor_by_admin(db, auth_ctx=auth_ctx, payload=payload)


@router.get("/purchase-orders", response_model=AdminPoListResponse)
def list_purchase_orders(
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> AdminPoListResponse:
    """List Purchase Orders with assignment, delivery progress, and Decimal totals."""
    return po_service.list_purchase_orders_for_admin(db, auth_ctx=auth_ctx)


@router.post("/purchase-orders", response_model=AdminPoDetailResponse, status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    payload: AdminPoCreateRequest,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> AdminPoDetailResponse:
    """Create a Purchase Order with line items and optional Receiver assignment."""
    return po_service.create_purchase_order_by_admin(db, auth_ctx=auth_ctx, payload=payload)


@router.get("/purchase-orders/{po_id}", response_model=AdminPoDetailResponse)
def get_purchase_order_detail(
    po_id: int = Path(..., ge=1),
    auth_ctx: AuthContext = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
) -> AdminPoDetailResponse:
    """Inspect a Purchase Order, its items, Receiver assignment, and linked GRNs."""
    return po_service.get_purchase_order_detail_for_admin(db, auth_ctx=auth_ctx, po_id=po_id)


@router.patch("/purchase-orders/{po_id}/assign-receiver", response_model=AdminPoDetailResponse)
def assign_purchase_order_receiver(
    payload: AdminAssignReceiverRequest,
    po_id: int = Path(..., ge=1),
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> AdminPoDetailResponse:
    """Assign or reassign an active Receiver to a Purchase Order."""
    return po_service.assign_po_receiver_by_admin(
        db,
        auth_ctx=auth_ctx,
        po_id=po_id,
        assigned_receiver_id=payload.assigned_receiver_id,
    )


@router.patch("/purchase-orders/{po_id}/status", response_model=AdminPoDetailResponse)
def update_purchase_order_status(
    payload: AdminPoStatusUpdateRequest,
    po_id: int = Path(..., ge=1),
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Admin")),
    db: Session = Depends(get_db),
) -> AdminPoDetailResponse:
    """Update Purchase Order lifecycle status."""
    return po_service.update_po_status_by_admin(
        db,
        auth_ctx=auth_ctx,
        po_id=po_id,
        new_status=payload.status,
    )
