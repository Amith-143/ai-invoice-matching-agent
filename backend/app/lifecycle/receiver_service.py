"""Goods Receiver service for viewing assigned POs, delivery progress, and audited GRN submission."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth.service import AuthContext, AuthError
from app.db.models.auth import User
from app.db.models.masters import DeliveryNote, DnLine, PoLine, PurchaseOrder
from app.lifecycle.audit_service import append_audit_event
from app.lifecycle.state_machine import WorkflowError
from app.schemas.receiver import (
    CreateGrnRequest,
    GrnDetailDto,
    GrnLineDto,
    GrnListResponse,
    ReceiverPoDetailResponse,
    ReceiverPoLineSummary,
    ReceiverPoListResponse,
    ReceiverPoSummary,
)

QTY_SCALE = Decimal("0.0001")
ZERO_QTY = Decimal("0.0000")
MAX_QTY = Decimal("9999999999.9999")


def _require_receiver_role(auth_ctx: AuthContext) -> None:
    if "Receiver" not in auth_ctx.roles:
        raise AuthError(
            403,
            "INSUFFICIENT_ROLE",
            "Requires role: Receiver.",
            details={"required_roles": ["Receiver"]},
        )


def _quantize_qty(value: Decimal, field_name: str) -> Decimal:
    if not value.is_finite():
        raise WorkflowError(422, "INVALID_QUANTITY", f"{field_name} must be a finite number.")
    q = value.quantize(QTY_SCALE, rounding=ROUND_HALF_UP)
    if q < ZERO_QTY or q > MAX_QTY:
        raise WorkflowError(422, "INVALID_QUANTITY", f"{field_name} is out of allowed numeric bounds.")
    return q


def _ensure_po_visible_to_receiver(po: PurchaseOrder, receiver_user_id: int) -> None:
    if po.assigned_receiver_id is not None and po.assigned_receiver_id != receiver_user_id:
        raise AuthError(
            403,
            "PO_NOT_ASSIGNED_TO_RECEIVER",
            "This Purchase Order is assigned to a different Goods Receiver.",
        )


def _aggregate_po_line_receipts(
    delivery_notes: list[DeliveryNote],
) -> tuple[dict[int, Decimal], dict[int, Decimal], dict[int, Decimal]]:
    received_by_line: dict[int, Decimal] = defaultdict(lambda: ZERO_QTY)
    accepted_by_line: dict[int, Decimal] = defaultdict(lambda: ZERO_QTY)
    rejected_by_line: dict[int, Decimal] = defaultdict(lambda: ZERO_QTY)
    for dn in delivery_notes:
        for line in dn.lines:
            if line.po_line_id is None:
                continue
            received_by_line[line.po_line_id] += Decimal(line.qty_received)
            accepted_by_line[line.po_line_id] += Decimal(line.qty_accepted)
            rejected_by_line[line.po_line_id] += Decimal(getattr(line, "qty_rejected", ZERO_QTY) or ZERO_QTY)
    return received_by_line, accepted_by_line, rejected_by_line


def _compute_po_delivery_status(
    po_lines: list[PoLine],
    received_by_line: dict[int, Decimal],
    accepted_by_line: dict[int, Decimal],
) -> str:
    if not po_lines:
        return "pending"
    all_completed = all(
        accepted_by_line.get(pl.id, ZERO_QTY) >= Decimal(pl.qty_ordered)
        for pl in po_lines
    )
    if all_completed:
        return "completed"
    any_received = any(
        received_by_line.get(pl.id, ZERO_QTY) > ZERO_QTY
        or accepted_by_line.get(pl.id, ZERO_QTY) > ZERO_QTY
        for pl in po_lines
    )
    return "partially_received" if any_received else "pending"


def _build_po_summary(po: PurchaseOrder) -> ReceiverPoSummary:
    rec_map, accepted_by_line, rej_map = _aggregate_po_line_receipts(po.delivery_notes)
    sorted_lines = sorted(po.lines, key=lambda l: l.line_no)
    total_ordered = sum((Decimal(pl.qty_ordered) for pl in sorted_lines), ZERO_QTY)
    total_received = ZERO_QTY
    total_accepted = ZERO_QTY
    total_rejected = ZERO_QTY
    total_remaining = ZERO_QTY
    for pl in sorted_lines:
        rec = rec_map.get(pl.id, ZERO_QTY)
        acc = accepted_by_line.get(pl.id, ZERO_QTY)
        rej = rej_map.get(pl.id, ZERO_QTY)
        total_received += rec
        total_accepted += acc
        total_rejected += rej
        rem = Decimal(pl.qty_ordered) - acc
        if rem > ZERO_QTY:
            total_remaining += rem
    item_names = [pl.item_name for pl in sorted_lines]
    if not item_names:
        items_summary = "No items"
    elif len(item_names) == 1:
        items_summary = item_names[0]
    else:
        items_summary = f"{item_names[0]} (+{len(item_names) - 1} more)"
    delivery_status = _compute_po_delivery_status(sorted_lines, rec_map, accepted_by_line)
    return ReceiverPoSummary(
        id=po.id,
        po_number=po.po_number,
        vendor_id=po.vendor_id,
        supplier_name=po.vendor.name if po.vendor else "",
        supplier_gstin=po.vendor.gstin if po.vendor else "",
        po_date=po.po_date,
        expected_delivery_date=getattr(po, "expected_delivery_date", None),
        status=po.status,
        delivery_status=delivery_status,
        assigned_receiver_id=po.assigned_receiver_id,
        line_count=len(sorted_lines),
        ordered_items_summary=items_summary,
        total_ordered_qty=total_ordered.quantize(QTY_SCALE),
        total_received_qty=total_received.quantize(QTY_SCALE),
        total_accepted_qty=total_accepted.quantize(QTY_SCALE),
        total_rejected_qty=total_rejected.quantize(QTY_SCALE),
        total_remaining_qty=total_remaining.quantize(QTY_SCALE),
        grn_count=len(po.delivery_notes),
    )


def _load_users_map(db: Session, user_ids: set[int]) -> dict[int, User]:
    if not user_ids:
        return {}
    rows = db.execute(select(User).where(User.id.in_(sorted(user_ids)))).scalars().all()
    return {u.id: u for u in rows}


def _to_grn_detail_dto(
    dn: DeliveryNote,
    *,
    po: PurchaseOrder,
    po_lines_by_id: dict[int, PoLine],
    users_by_id: dict[int, User],
) -> GrnDetailDto:
    receiver = users_by_id.get(dn.received_by) if dn.received_by is not None else None
    total_rec = ZERO_QTY
    total_acc = ZERO_QTY
    total_rej = ZERO_QTY
    lines_dto = []
    for line in sorted(dn.lines, key=lambda l: l.id):
        po_line = po_lines_by_id.get(line.po_line_id) if line.po_line_id is not None else None
        rej_val = getattr(line, "qty_rejected", ZERO_QTY) or ZERO_QTY
        total_rec += Decimal(line.qty_received)
        total_acc += Decimal(line.qty_accepted)
        total_rej += Decimal(rej_val)
        lines_dto.append(
            GrnLineDto(
                id=line.id,
                po_line_id=line.po_line_id,
                item_code=line.item_code,
                item_name=line.item_name,
                ordered_qty=po_line.qty_ordered if po_line is not None else None,
                qty_received=line.qty_received,
                qty_accepted=line.qty_accepted,
                qty_rejected=rej_val,
                remarks=line.remarks,
            )
        )
    if total_acc == ZERO_QTY and total_rej > ZERO_QTY:
        grn_status = "Rejected"
    elif total_rej > ZERO_QTY:
        grn_status = "Partial Reject"
    else:
        grn_status = "Accepted"
    return GrnDetailDto(
        id=dn.id,
        grn_number=dn.dn_number,
        po_id=po.id,
        po_number=po.po_number,
        supplier_name=po.vendor.name if po.vendor else "",
        supplier_gstin=po.vendor.gstin if po.vendor else "",
        received_date=dn.received_date,
        received_by=dn.received_by,
        receiver_username=receiver.username if receiver else None,
        receiver_full_name=receiver.full_name if receiver else None,
        remarks=dn.remarks,
        total_received_qty=total_rec.quantize(QTY_SCALE),
        total_accepted_qty=total_acc.quantize(QTY_SCALE),
        total_rejected_qty=total_rej.quantize(QTY_SCALE),
        status=grn_status,
        created_at=dn.created_at,
        lines=lines_dto,
    )


def list_receiver_purchase_orders(db: Session, *, auth_ctx: AuthContext) -> ReceiverPoListResponse:
    """List Purchase Orders visible to this Goods Receiver (assigned or unassigned)."""
    _require_receiver_role(auth_ctx)
    pos = (
        db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.vendor),
                selectinload(PurchaseOrder.lines),
                selectinload(PurchaseOrder.delivery_notes).selectinload(DeliveryNote.lines),
            )
            .where(
                or_(
                    PurchaseOrder.assigned_receiver_id.is_(None),
                    PurchaseOrder.assigned_receiver_id == auth_ctx.user.id,
                )
            )
            .order_by(PurchaseOrder.po_date.desc(), PurchaseOrder.id.desc())
        )
        .scalars()
        .all()
    )
    items = [_build_po_summary(po) for po in pos]
    return ReceiverPoListResponse(items=items, total=len(items))


def get_receiver_purchase_order_detail(
    db: Session,
    *,
    auth_ctx: AuthContext,
    po_id: int,
) -> ReceiverPoDetailResponse:
    """Return PO line-item quantities, cumulative delivery progress, and linked GRNs."""
    _require_receiver_role(auth_ctx)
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
    _ensure_po_visible_to_receiver(po, auth_ctx.user.id)

    rec_map, acc_map, rej_map = _aggregate_po_line_receipts(po.delivery_notes)
    po_lines_sorted = sorted(po.lines, key=lambda l: l.line_no)
    po_lines_by_id = {pl.id: pl for pl in po_lines_sorted}

    lines_summary = []
    for pl in po_lines_sorted:
        prior_rec = rec_map.get(pl.id, ZERO_QTY).quantize(QTY_SCALE)
        prior_acc = acc_map.get(pl.id, ZERO_QTY).quantize(QTY_SCALE)
        prior_rej = rej_map.get(pl.id, ZERO_QTY).quantize(QTY_SCALE)
        remaining = max(ZERO_QTY, (Decimal(pl.qty_ordered) - prior_acc)).quantize(QTY_SCALE)
        lines_summary.append(
            ReceiverPoLineSummary(
                id=pl.id,
                line_no=pl.line_no,
                item_code=pl.item_code,
                item_name=pl.item_name,
                hsn_code=pl.hsn_code,
                qty_ordered=pl.qty_ordered,
                prior_received_qty=prior_rec,
                prior_accepted_qty=prior_acc,
                prior_rejected_qty=prior_rej,
                remaining_qty=remaining,
                unit_price=pl.unit_price,
                gst_rate=pl.gst_rate,
            )
        )

    user_ids = {dn.received_by for dn in po.delivery_notes if dn.received_by is not None}
    users_by_id = _load_users_map(db, user_ids)
    grns = [
        _to_grn_detail_dto(dn, po=po, po_lines_by_id=po_lines_by_id, users_by_id=users_by_id)
        for dn in sorted(po.delivery_notes, key=lambda d: (d.created_at, d.id), reverse=True)
    ]
    return ReceiverPoDetailResponse(
        po=_build_po_summary(po),
        lines=lines_summary,
        grns=grns,
    )


def create_grn(
    db: Session,
    *,
    auth_ctx: AuthContext,
    payload: CreateGrnRequest,
) -> GrnDetailDto:
    """Validate received/accepted/rejected quantities against PO remaining qty and submit GRN."""
    _require_receiver_role(auth_ctx)

    po = db.execute(
        select(PurchaseOrder)
        .where(PurchaseOrder.id == payload.po_id)
        .with_for_update()
    ).scalar_one_or_none()
    if po is None:
        raise WorkflowError(404, "PO_NOT_FOUND", f"Purchase Order #{payload.po_id} was not found.")
    _ensure_po_visible_to_receiver(po, auth_ctx.user.id)

    if po.status not in ("open", "partially_billed"):
        raise WorkflowError(
            409,
            "PO_CLOSED_FOR_RECEIPT",
            f"Purchase Order '{po.po_number}' has status '{po.status}' and cannot accept new deliveries.",
        )

    po_lines = (
        db.execute(select(PoLine).where(PoLine.po_id == po.id).with_for_update())
        .scalars()
        .all()
    )
    po_lines_by_id = {pl.id: pl for pl in po_lines}

    # Lock existing delivery notes for this PO under REPEATABLE READ before computing remaining qty
    db.execute(
        select(DeliveryNote.id).where(DeliveryNote.po_id == po.id).with_for_update()
    ).scalars().all()
    existing_dns = (
        db.execute(
            select(DeliveryNote)
            .options(selectinload(DeliveryNote.lines))
            .where(DeliveryNote.po_id == po.id)
        )
        .scalars()
        .all()
    )
    prior_received_by_line, prior_accepted_by_line, _ = _aggregate_po_line_receipts(existing_dns)
    if po_lines and all(
        Decimal(pl.qty_ordered) - prior_accepted_by_line.get(pl.id, ZERO_QTY) <= ZERO_QTY
        for pl in po_lines
    ):
        raise WorkflowError(
            409,
            "PO_ALREADY_FULLY_RECEIVED",
            f"Purchase Order '{po.po_number}' is already fully received and cannot accept additional deliveries.",
        )

    seen_po_line_ids: set[int] = set()
    validated_lines: list[tuple[PoLine, Decimal, Decimal, Decimal, Optional[str]]] = []
    for item in payload.lines:
        if item.po_line_id in seen_po_line_ids:
            raise WorkflowError(
                422,
                "DUPLICATE_PO_LINE",
                f"Duplicate PO line #{item.po_line_id} in GRN submission.",
            )
        seen_po_line_ids.add(item.po_line_id)

        po_line = po_lines_by_id.get(item.po_line_id)
        if po_line is None:
            raise WorkflowError(
                422,
                "INVALID_PO_LINE",
                f"PO line #{item.po_line_id} does not belong to Purchase Order '{po.po_number}'.",
            )

        qty_received = _quantize_qty(item.qty_received, "qty_received")
        qty_accepted = _quantize_qty(item.qty_accepted, "qty_accepted")
        qty_rejected = _quantize_qty(item.qty_rejected, "qty_rejected")

        if qty_received <= ZERO_QTY:
            raise WorkflowError(422, "INVALID_QUANTITY", "Received quantity must be greater than zero.")
        if qty_accepted > qty_received:
            raise WorkflowError(
                422,
                "ACCEPTED_EXCEEDS_RECEIVED",
                f"Accepted quantity for '{po_line.item_name}' cannot exceed physically received quantity.",
            )
        if qty_accepted + qty_rejected != qty_received:
            raise WorkflowError(
                422,
                "INVALID_QUANTITY_SPLIT",
                f"Accepted plus rejected quantity for '{po_line.item_name}' must equal received quantity.",
            )

        prior_accepted = prior_accepted_by_line.get(po_line.id, ZERO_QTY)
        remaining_qty = max(ZERO_QTY, Decimal(po_line.qty_ordered) - prior_accepted).quantize(QTY_SCALE)
        if qty_received > remaining_qty:
            raise WorkflowError(
                422,
                "GRN_QTY_EXCEEDS_REMAINING_PO",
                f"Received quantity ({qty_received}) for '{po_line.item_name}' exceeds remaining PO quantity ({remaining_qty}).",
                details={
                    "po_line_id": po_line.id,
                    "qty_ordered": str(po_line.qty_ordered),
                    "prior_accepted_qty": str(prior_accepted.quantize(QTY_SCALE)),
                    "remaining_qty": str(remaining_qty),
                    "qty_received": str(qty_received),
                },
            )
        validated_lines.append((po_line, qty_received, qty_accepted, qty_rejected, item.remarks))

    grn_number = payload.grn_number
    if not grn_number:
        seq = len(existing_dns) + 1
        base = f"GRN-{po.id}-{seq:03d}"[:40]
        while (
            db.execute(
                select(DeliveryNote.id).where(DeliveryNote.dn_number == base)
            ).scalar_one_or_none()
            is not None
        ):
            seq += 1
            base = f"GRN-{po.id}-{seq:03d}"[:40]
        grn_number = base
    else:
        conflict = db.execute(
            select(DeliveryNote.id).where(DeliveryNote.dn_number == grn_number)
        ).scalar_one_or_none()
        if conflict is not None:
            raise WorkflowError(409, "GRN_NUMBER_EXISTS", f"GRN number '{grn_number}' already exists.")

    try:
        dn = DeliveryNote(
            po_id=po.id,
            dn_number=grn_number,
            received_date=payload.received_date,
            received_by=auth_ctx.user.id,
            remarks=payload.remarks,
        )
        db.add(dn)
        db.flush()

        for po_line, qty_rec, qty_acc, qty_rej, line_remarks in validated_lines:
            db.add(
                DnLine(
                    dn_id=dn.id,
                    po_line_id=po_line.id,
                    item_code=po_line.item_code,
                    item_name=po_line.item_name,
                    qty_received=qty_rec,
                    qty_accepted=qty_acc,
                    qty_rejected=qty_rej,
                    remarks=line_remarks,
                )
            )
        db.flush()

        updated_received = dict(prior_received_by_line)
        updated_accepted = dict(prior_accepted_by_line)
        for po_line, qty_rec, qty_acc, _qty_rej, _remarks in validated_lines:
            updated_received[po_line.id] = updated_received.get(po_line.id, ZERO_QTY) + qty_rec
            updated_accepted[po_line.id] = updated_accepted.get(po_line.id, ZERO_QTY) + qty_acc
        po.delivery_status = _compute_po_delivery_status(po_lines, updated_received, updated_accepted)
        db.flush()

        append_audit_event(
            db,
            action="GRN_SUBMITTED",
            entity_type="delivery_note",
            entity_id=str(dn.id),
            actor_id=auth_ctx.user.id,
            actor_role_snapshot=",".join(sorted(auth_ctx.roles)) or "Receiver",
            reason=payload.remarks,
            after_json={
                "grn_number": dn.dn_number,
                "po_id": po.id,
                "po_number": po.po_number,
                "received_date": dn.received_date.isoformat(),
                "lines": [
                    {
                        "po_line_id": po_line.id,
                        "item_name": po_line.item_name,
                        "qty_received": str(qty_rec),
                        "qty_accepted": str(qty_acc),
                        "qty_rejected": str(qty_rej),
                    }
                    for po_line, qty_rec, qty_acc, qty_rej, _ in validated_lines
                ],
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise WorkflowError(409, "GRN_NUMBER_EXISTS", f"GRN number '{grn_number}' already exists.") from exc

    return get_receiver_grn_detail(db, auth_ctx=auth_ctx, grn_id=dn.id)


def list_receiver_grns(db: Session, *, auth_ctx: AuthContext) -> GrnListResponse:
    """List submitted Goods Received Notes visible to this Receiver."""
    _require_receiver_role(auth_ctx)
    dns = (
        db.execute(
            select(DeliveryNote)
            .join(PurchaseOrder, PurchaseOrder.id == DeliveryNote.po_id)
            .options(
                selectinload(DeliveryNote.lines),
                selectinload(DeliveryNote.purchase_order).selectinload(PurchaseOrder.vendor),
                selectinload(DeliveryNote.purchase_order).selectinload(PurchaseOrder.lines),
            )
            .where(
                or_(
                    DeliveryNote.received_by == auth_ctx.user.id,
                    PurchaseOrder.assigned_receiver_id.is_(None),
                    PurchaseOrder.assigned_receiver_id == auth_ctx.user.id,
                )
            )
            .order_by(DeliveryNote.created_at.desc(), DeliveryNote.id.desc())
        )
        .scalars()
        .all()
    )
    user_ids = {dn.received_by for dn in dns if dn.received_by is not None}
    users_by_id = _load_users_map(db, user_ids)
    items = []
    for dn in dns:
        po = dn.purchase_order
        po_lines_by_id = {pl.id: pl for pl in po.lines}
        items.append(_to_grn_detail_dto(dn, po=po, po_lines_by_id=po_lines_by_id, users_by_id=users_by_id))
    return GrnListResponse(items=items, total=len(items))


def get_receiver_grn_detail(db: Session, *, auth_ctx: AuthContext, grn_id: int) -> GrnDetailDto:
    """Return full GRN details scoped to this Goods Receiver."""
    _require_receiver_role(auth_ctx)
    dn = db.execute(
        select(DeliveryNote)
        .options(
            selectinload(DeliveryNote.lines),
            selectinload(DeliveryNote.purchase_order).selectinload(PurchaseOrder.vendor),
            selectinload(DeliveryNote.purchase_order).selectinload(PurchaseOrder.lines),
        )
        .where(DeliveryNote.id == grn_id)
    ).scalar_one_or_none()
    if dn is None:
        raise WorkflowError(404, "GRN_NOT_FOUND", f"Goods Received Note #{grn_id} was not found.")
    po = dn.purchase_order
    if dn.received_by != auth_ctx.user.id:
        _ensure_po_visible_to_receiver(po, auth_ctx.user.id)

    users_by_id = _load_users_map(db, {dn.received_by} if dn.received_by is not None else set())
    po_lines_by_id = {pl.id: pl for pl in po.lines}
    return _to_grn_detail_dto(dn, po=po, po_lines_by_id=po_lines_by_id, users_by_id=users_by_id)
