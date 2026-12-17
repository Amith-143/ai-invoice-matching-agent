"""Admin Vendor & Purchase Order management service with Decimal integrity and audit logging."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth.service import AuthContext, AuthError
from app.core.decimal_utils import (
    FinancialValueError,
    compute_gst_amount,
    compute_line_amount,
    quantize_currency,
)
from app.db.models.auth import Role, User, UserRole
from app.db.models.masters import DeliveryNote, PoLine, PurchaseOrder, Vendor
from app.lifecycle.audit_service import append_audit_event
from app.lifecycle.receiver_service import (
    QTY_SCALE,
    ZERO_QTY,
    _aggregate_po_line_receipts,
    _compute_po_delivery_status,
    _load_users_map,
    _to_grn_detail_dto,
)
from app.lifecycle.state_machine import WorkflowError
from app.schemas.admin_po import (
    AdminPoCreateRequest,
    AdminPoDetailResponse,
    AdminPoLineDto,
    AdminPoListResponse,
    AdminPoSummaryDto,
    CreateVendorRequest,
    VendorListResponse,
    VendorSummaryDto,
)


def _require_admin_role(auth_ctx: AuthContext) -> None:
    if "Admin" not in auth_ctx.roles:
        raise AuthError(
            403,
            "INSUFFICIENT_ROLE",
            "Requires role: Admin.",
            details={"required_roles": ["Admin"]},
        )


def _validate_active_receiver(db: Session, receiver_user_id: int) -> User:
    receiver = db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.id == receiver_user_id)
    ).scalar_one_or_none()
    if receiver is None:
        raise WorkflowError(
            422,
            "INVALID_RECEIVER_ASSIGNMENT",
            f"Receiver account #{receiver_user_id} was not found.",
        )
    if not receiver.is_active:
        raise WorkflowError(
            422,
            "INVALID_RECEIVER_ASSIGNMENT",
            f"Receiver account '{receiver.username}' is disabled and cannot be assigned POs.",
        )
    role_names = {ur.role.name for ur in receiver.roles if ur.role is not None}
    if "Receiver" not in role_names:
        raise WorkflowError(
            422,
            "INVALID_RECEIVER_ASSIGNMENT",
            f"User '{receiver.username}' does not hold the Receiver role.",
        )
    return receiver


def _compute_po_totals_and_line_amounts(
    lines: list[PoLine],
) -> tuple[Decimal, Decimal, Decimal, dict[int, tuple[Decimal, Decimal, Decimal]]]:
    total_before_gst = Decimal("0.00")
    total_gst = Decimal("0.00")
    per_line: dict[int, tuple[Decimal, Decimal, Decimal]] = {}
    for pl in lines:
        taxable = compute_line_amount(Decimal(pl.qty_ordered), Decimal(pl.unit_price))
        gst = compute_gst_amount(taxable, Decimal(pl.gst_rate))
        line_total = quantize_currency(taxable + gst, field_name="line_total", allow_negative=False)
        total_before_gst = quantize_currency(
            total_before_gst + taxable, field_name="total_before_gst", allow_negative=False
        )
        total_gst = quantize_currency(
            total_gst + gst, field_name="total_gst_amount", allow_negative=False
        )
        per_line[pl.id] = (taxable, gst, line_total)
    total_po_value = quantize_currency(
        total_before_gst + total_gst, field_name="total_po_value", allow_negative=False
    )
    return total_before_gst, total_gst, total_po_value, per_line


def _build_admin_po_summary(
    po: PurchaseOrder,
    *,
    users_by_id: dict[int, User],
) -> AdminPoSummaryDto:
    rec_map, acc_map, rej_map = _aggregate_po_line_receipts(po.delivery_notes)
    sorted_lines = sorted(po.lines, key=lambda l: l.line_no)
    total_ordered = ZERO_QTY
    total_received = ZERO_QTY
    total_accepted = ZERO_QTY
    total_rejected = ZERO_QTY
    total_remaining = ZERO_QTY
    for pl in sorted_lines:
        ordered = Decimal(pl.qty_ordered)
        rec = rec_map.get(pl.id, ZERO_QTY)
        acc = acc_map.get(pl.id, ZERO_QTY)
        rej = rej_map.get(pl.id, ZERO_QTY)
        total_ordered += ordered
        total_received += rec
        total_accepted += acc
        total_rejected += rej
        rem = ordered - acc
        if rem > ZERO_QTY:
            total_remaining += rem

    try:
        total_before_gst, total_gst, total_po_value, _ = _compute_po_totals_and_line_amounts(
            sorted_lines
        )
    except FinancialValueError:
        total_before_gst = Decimal(po.total_before_gst)
        total_gst = Decimal("0.00")
        total_po_value = total_before_gst

    receiver = (
        users_by_id.get(po.assigned_receiver_id)
        if po.assigned_receiver_id is not None
        else None
    )
    item_names = [pl.item_name for pl in sorted_lines]
    if not item_names:
        items_summary = "No items"
    elif len(item_names) == 1:
        items_summary = item_names[0]
    else:
        items_summary = f"{item_names[0]} (+{len(item_names) - 1} more)"

    delivery_status = _compute_po_delivery_status(sorted_lines, rec_map, acc_map)

    return AdminPoSummaryDto(
        id=po.id,
        po_number=po.po_number,
        vendor_id=po.vendor_id,
        supplier_name=po.vendor.name if po.vendor else "",
        supplier_gstin=po.vendor.gstin if po.vendor else "",
        po_date=po.po_date,
        expected_delivery_date=getattr(po, "expected_delivery_date", None),
        bill_to_state_code=po.bill_to_state_code,
        ship_to_state_code=po.ship_to_state_code,
        status=po.status,
        delivery_status=delivery_status,
        assigned_receiver_id=po.assigned_receiver_id,
        assigned_receiver_username=receiver.username if receiver else None,
        assigned_receiver_full_name=receiver.full_name if receiver else None,
        line_count=len(sorted_lines),
        ordered_items_summary=items_summary,
        total_before_gst=total_before_gst,
        total_gst_amount=total_gst,
        total_po_value=total_po_value,
        total_ordered_qty=str(total_ordered.quantize(QTY_SCALE)),
        total_received_qty=str(total_received.quantize(QTY_SCALE)),
        total_accepted_qty=str(total_accepted.quantize(QTY_SCALE)),
        total_rejected_qty=str(total_rejected.quantize(QTY_SCALE)),
        total_remaining_qty=str(total_remaining.quantize(QTY_SCALE)),
        grn_count=len(po.delivery_notes),
        created_at=po.created_at,
    )


def list_vendors_for_admin(db: Session, *, auth_ctx: AuthContext) -> VendorListResponse:
    _require_admin_role(auth_ctx)
    rows = db.execute(select(Vendor).order_by(Vendor.name.asc(), Vendor.id.asc())).scalars().all()
    items = [
        VendorSummaryDto(
            id=v.id,
            name=v.name,
            gstin=v.gstin,
            state_name=v.state_name,
            state_code=v.state_code,
            is_active=bool(v.is_active),
            created_at=v.created_at,
        )
        for v in rows
    ]
    return VendorListResponse(items=items, total=len(items))


def create_vendor_by_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    payload: CreateVendorRequest,
) -> VendorSummaryDto:
    _require_admin_role(auth_ctx)
    existing = db.execute(
        select(Vendor.id).where(func.upper(Vendor.gstin) == payload.gstin)
    ).scalar_one_or_none()
    if existing is not None:
        raise WorkflowError(
            409,
            "VENDOR_GSTIN_EXISTS",
            f"A supplier with GSTIN '{payload.gstin}' already exists.",
        )

    try:
        vendor = Vendor(
            name=payload.name,
            gstin=payload.gstin,
            state_name=payload.state_name,
            state_code=payload.state_code,
            is_active=True,
        )
        db.add(vendor)
        db.flush()

        append_audit_event(
            db,
            action="VENDOR_CREATED",
            entity_type="vendor",
            entity_id=str(vendor.id),
            actor_id=auth_ctx.user.id,
            actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "Admin",
            after_json={
                "vendor_id": vendor.id,
                "name": vendor.name,
                "gstin": vendor.gstin,
                "state_code": vendor.state_code,
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise WorkflowError(
            409,
            "VENDOR_GSTIN_EXISTS",
            f"A supplier with GSTIN '{payload.gstin}' already exists.",
        ) from exc

    db.refresh(vendor)
    return VendorSummaryDto(
        id=vendor.id,
        name=vendor.name,
        gstin=vendor.gstin,
        state_name=vendor.state_name,
        state_code=vendor.state_code,
        is_active=bool(vendor.is_active),
        created_at=vendor.created_at,
    )


def list_purchase_orders_for_admin(db: Session, *, auth_ctx: AuthContext) -> AdminPoListResponse:
    _require_admin_role(auth_ctx)
    pos = (
        db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.vendor),
                selectinload(PurchaseOrder.lines),
                selectinload(PurchaseOrder.delivery_notes).selectinload(DeliveryNote.lines),
            )
            .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
        )
        .scalars()
        .all()
    )
    user_ids = {po.assigned_receiver_id for po in pos if po.assigned_receiver_id is not None}
    users_by_id = _load_users_map(db, user_ids)
    items = [_build_admin_po_summary(po, users_by_id=users_by_id) for po in pos]
    return AdminPoListResponse(items=items, total=len(items))


def get_purchase_order_detail_for_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    po_id: int,
) -> AdminPoDetailResponse:
    _require_admin_role(auth_ctx)
    po = db.execute(
        select(PurchaseOrder)
        .options(
            selectinload(PurchaseOrder.vendor),
            selectinload(PurchaseOrder.lines),
            selectinload(PurchaseOrder.delivery_notes).selectinload(DeliveryNote.lines),
        )
        .where(PurchaseOrder.id == po_id)
    ).scalar_one_or_none()
    if po is None:
        raise WorkflowError(404, "PO_NOT_FOUND", f"Purchase Order #{po_id} was not found.")

    rec_map, acc_map, rej_map = _aggregate_po_line_receipts(po.delivery_notes)
    sorted_lines = sorted(po.lines, key=lambda l: l.line_no)
    po_lines_by_id = {pl.id: pl for pl in sorted_lines}
    _, _, _, line_amounts = _compute_po_totals_and_line_amounts(sorted_lines)

    line_dtos = []
    for pl in sorted_lines:
        taxable, gst, line_total = line_amounts[pl.id]
        prior_rec = rec_map.get(pl.id, ZERO_QTY).quantize(QTY_SCALE)
        prior_acc = acc_map.get(pl.id, ZERO_QTY).quantize(QTY_SCALE)
        prior_rej = rej_map.get(pl.id, ZERO_QTY).quantize(QTY_SCALE)
        remaining = max(ZERO_QTY, Decimal(pl.qty_ordered) - prior_acc).quantize(QTY_SCALE)
        line_dtos.append(
            AdminPoLineDto(
                id=pl.id,
                line_no=pl.line_no,
                item_code=pl.item_code,
                item_name=pl.item_name,
                hsn_code=pl.hsn_code,
                qty_ordered=pl.qty_ordered,
                unit_price=pl.unit_price,
                gst_rate=pl.gst_rate,
                taxable_amount=taxable,
                gst_amount=gst,
                line_total=line_total,
                prior_received_qty=str(prior_rec),
                prior_accepted_qty=str(prior_acc),
                prior_rejected_qty=str(prior_rej),
                remaining_qty=str(remaining),
            )
        )

    user_ids = {dn.received_by for dn in po.delivery_notes if dn.received_by is not None}
    if po.assigned_receiver_id is not None:
        user_ids.add(po.assigned_receiver_id)
    users_by_id = _load_users_map(db, user_ids)

    grns = [
        _to_grn_detail_dto(dn, po=po, po_lines_by_id=po_lines_by_id, users_by_id=users_by_id)
        for dn in sorted(po.delivery_notes, key=lambda d: (d.created_at, d.id), reverse=True)
    ]
    return AdminPoDetailResponse(
        po=_build_admin_po_summary(po, users_by_id=users_by_id),
        lines=line_dtos,
        grns=grns,
    )


def create_purchase_order_by_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    payload: AdminPoCreateRequest,
) -> AdminPoDetailResponse:
    _require_admin_role(auth_ctx)

    dup = db.execute(
        select(PurchaseOrder.id).where(
            func.lower(PurchaseOrder.po_number) == payload.po_number.lower()
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise WorkflowError(
            409,
            "PO_NUMBER_EXISTS",
            f"Purchase Order number '{payload.po_number}' already exists.",
        )

    vendor = db.get(Vendor, payload.vendor_id)
    if vendor is None or not vendor.is_active:
        raise WorkflowError(
            422,
            "INVALID_VENDOR",
            f"Supplier #{payload.vendor_id} was not found or is inactive.",
        )

    assigned_receiver: Optional[User] = None
    if payload.assigned_receiver_id is not None:
        assigned_receiver = _validate_active_receiver(db, payload.assigned_receiver_id)

    try:
        total_before_gst = Decimal("0.00")
        total_gst = Decimal("0.00")
        computed_lines: list[tuple[int, object]] = []
        for idx, item in enumerate(payload.lines, start=1):
            taxable = compute_line_amount(item.qty_ordered, item.unit_price)
            line_gst = compute_gst_amount(taxable, item.gst_rate)
            quantize_currency(taxable + line_gst, field_name="line_total", allow_negative=False)
            total_before_gst = quantize_currency(
                total_before_gst + taxable,
                field_name="total_before_gst",
                allow_negative=False,
            )
            total_gst = quantize_currency(
                total_gst + line_gst,
                field_name="total_gst_amount",
                allow_negative=False,
            )
            computed_lines.append((idx, item))
        quantize_currency(
            total_before_gst + total_gst,
            field_name="total_po_value",
            allow_negative=False,
        )
    except FinancialValueError as exc:
        raise WorkflowError(422, "INVALID_FINANCIAL_VALUE", str(exc)) from exc

    try:
        po = PurchaseOrder(
            po_number=payload.po_number,
            vendor_id=vendor.id,
            po_date=payload.po_date,
            expected_delivery_date=payload.expected_delivery_date,
            total_before_gst=total_before_gst,
            bill_to_state_code=payload.bill_to_state_code,
            ship_to_state_code=payload.ship_to_state_code,
            status="open",
            delivery_status="pending",
            assigned_receiver_id=assigned_receiver.id if assigned_receiver else None,
        )
        db.add(po)
        db.flush()

        for idx, item in computed_lines:
            db.add(
                PoLine(
                    po_id=po.id,
                    line_no=idx,
                    item_code=item.item_code,
                    item_name=item.item_name,
                    hsn_code=item.hsn_code,
                    qty_ordered=item.qty_ordered,
                    unit_price=item.unit_price,
                    gst_rate=item.gst_rate,
                )
            )
        db.flush()

        append_audit_event(
            db,
            action="PO_CREATED",
            entity_type="purchase_order",
            entity_id=str(po.id),
            actor_id=auth_ctx.user.id,
            actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "Admin",
            after_json={
                "po_id": po.id,
                "po_number": po.po_number,
                "vendor_id": vendor.id,
                "vendor_name": vendor.name,
                "total_before_gst": str(total_before_gst),
                "assigned_receiver_id": assigned_receiver.id if assigned_receiver else None,
                "line_count": len(computed_lines),
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise WorkflowError(
            409,
            "PO_NUMBER_EXISTS",
            f"Purchase Order number '{payload.po_number}' already exists.",
        ) from exc

    return get_purchase_order_detail_for_admin(db, auth_ctx=auth_ctx, po_id=po.id)


def assign_po_receiver_by_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    po_id: int,
    assigned_receiver_id: Optional[int],
) -> AdminPoDetailResponse:
    _require_admin_role(auth_ctx)

    po = db.execute(
        select(PurchaseOrder)
        .where(PurchaseOrder.id == po_id)
        .with_for_update()
    ).scalar_one_or_none()
    if po is None:
        raise WorkflowError(404, "PO_NOT_FOUND", f"Purchase Order #{po_id} was not found.")

    if po.status in ("cancelled", "closed"):
        raise WorkflowError(
            409,
            "PO_ASSIGNMENT_LOCKED",
            f"Purchase Order '{po.po_number}' has status '{po.status}' and cannot be reassigned.",
        )

    new_receiver: Optional[User] = None
    if assigned_receiver_id is not None:
        new_receiver = _validate_active_receiver(db, assigned_receiver_id)

    previous_receiver_id = po.assigned_receiver_id
    po.assigned_receiver_id = new_receiver.id if new_receiver else None
    db.flush()

    append_audit_event(
        db,
        action="PO_RECEIVER_ASSIGNED",
        entity_type="purchase_order",
        entity_id=str(po.id),
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "Admin",
        before_json={"assigned_receiver_id": previous_receiver_id},
        after_json={
            "po_number": po.po_number,
            "assigned_receiver_id": po.assigned_receiver_id,
            "assigned_receiver_username": new_receiver.username if new_receiver else None,
        },
    )
    db.commit()
    return get_purchase_order_detail_for_admin(db, auth_ctx=auth_ctx, po_id=po.id)


def update_po_status_by_admin(
    db: Session,
    *,
    auth_ctx: AuthContext,
    po_id: int,
    new_status: str,
) -> AdminPoDetailResponse:
    _require_admin_role(auth_ctx)

    po = db.execute(
        select(PurchaseOrder)
        .where(PurchaseOrder.id == po_id)
        .with_for_update()
    ).scalar_one_or_none()
    if po is None:
        raise WorkflowError(404, "PO_NOT_FOUND", f"Purchase Order #{po_id} was not found.")

    previous_status = po.status
    if previous_status == "cancelled" and new_status != "cancelled":
        raise WorkflowError(
            409,
            "PO_STATUS_LOCKED",
            f"Cancelled Purchase Order '{po.po_number}' cannot be reopened.",
        )

    po.status = new_status
    db.flush()
    append_audit_event(
        db,
        action="PO_STATUS_UPDATED",
        entity_type="purchase_order",
        entity_id=str(po.id),
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "Admin",
        before_json={"status": previous_status},
        after_json={"po_number": po.po_number, "status": new_status},
    )
    db.commit()
    return get_purchase_order_detail_for_admin(db, auth_ctx=auth_ctx, po_id=po.id)
