"""Goods Receiver REST endpoints (/api/v1/receiver/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_db, require_roles, require_roles_with_csrf
from app.auth.service import AuthContext
from app.lifecycle import receiver_service
from app.schemas.receiver import (
    CreateGrnRequest,
    GrnDetailDto,
    GrnListResponse,
    ReceiverPoDetailResponse,
    ReceiverPoListResponse,
)

router = APIRouter(prefix="/receiver", tags=["receiver"])


@router.get("/purchase-orders", response_model=ReceiverPoListResponse)
def list_assigned_purchase_orders(
    auth_ctx: AuthContext = Depends(require_roles("Receiver")),
    db: Session = Depends(get_db),
) -> ReceiverPoListResponse:
    """List Purchase Orders visible to the signed-in Goods Receiver."""
    return receiver_service.list_receiver_purchase_orders(db, auth_ctx=auth_ctx)


@router.get("/purchase-orders/{po_id}", response_model=ReceiverPoDetailResponse)
def get_purchase_order_delivery_detail(
    po_id: int = Path(..., ge=1),
    auth_ctx: AuthContext = Depends(require_roles("Receiver")),
    db: Session = Depends(get_db),
) -> ReceiverPoDetailResponse:
    """Inspect PO items, remaining open quantities, and prior GRN submissions."""
    return receiver_service.get_receiver_purchase_order_detail(db, auth_ctx=auth_ctx, po_id=po_id)


@router.get("/grns", response_model=GrnListResponse)
def list_submitted_grns(
    auth_ctx: AuthContext = Depends(require_roles("Receiver")),
    db: Session = Depends(get_db),
) -> GrnListResponse:
    """List Goods Received Notes visible to the signed-in Goods Receiver."""
    return receiver_service.list_receiver_grns(db, auth_ctx=auth_ctx)


@router.get("/grns/{grn_id}", response_model=GrnDetailDto)
def get_grn_detail(
    grn_id: int = Path(..., ge=1),
    auth_ctx: AuthContext = Depends(require_roles("Receiver")),
    db: Session = Depends(get_db),
) -> GrnDetailDto:
    """Inspect full line-level details of one Goods Received Note."""
    return receiver_service.get_receiver_grn_detail(db, auth_ctx=auth_ctx, grn_id=grn_id)


@router.post("/grns", response_model=GrnDetailDto, status_code=status.HTTP_201_CREATED)
def submit_grn(
    payload: CreateGrnRequest,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Receiver")),
    db: Session = Depends(get_db),
) -> GrnDetailDto:
    """Submit a validated Goods Received Note (partial/damaged quantities supported)."""
    return receiver_service.create_grn(db, auth_ctx=auth_ctx, payload=payload)
