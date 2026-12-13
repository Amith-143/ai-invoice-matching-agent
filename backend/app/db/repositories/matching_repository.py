"""SQLAlchemy repository for loading matching inputs and persisting versioned matching runs.

Keeps SQL retrieval and persistence strictly decoupled from the pure-Python matching engine.
Concurrency protections:
- SHA-256 re-upload checks use UploadedDocument.file_sha256 UNIQUE constraint and append audit events.
- Confirmed business duplicates are backed by Invoice.canonical_registry_key UNIQUE constraint.
- Cumulative approved billing queries only Approved invoices (never Rejected/Duplicate/Extraction Failed).
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.db.models.auth import SystemConfig
from app.db.models.invoices import (
    Invoice,
    InvoiceLine,
    MatchingFinding,
    MatchingRun,
    UploadedDocument,
)
from app.db.models.masters import DeliveryNote, HsnRate, PurchaseOrder, Vendor
from app.lifecycle.audit_service import append_audit_event
from app.matching.contracts import (
    DeliveryNoteSnapshot,
    DnLineSnapshot,
    ExistingInvoiceSnapshot,
    HsnRateSnapshot,
    MatchingEvaluationResult,
    PoLineSnapshot,
    PriorBilledLineSnapshot,
    PurchaseOrderSnapshot,
    ToleranceConfig,
    VendorSnapshot,
)


def load_tolerance_config(db: Session, settings: Optional[Settings] = None) -> ToleranceConfig:
    """Load Admin-configurable tolerances from system_config table, falling back to Settings defaults."""
    cfg_rows = db.execute(select(SystemConfig)).scalars().all()
    cfg_map = {row.config_key: row.config_value for row in cfg_rows}
    return ToleranceConfig.from_config_map(cfg_map, settings or get_settings())


def find_existing_document_by_sha256(
    db: Session,
    file_sha256: str,
) -> Optional[UploadedDocument]:
    """Look up an uploaded PDF document by SHA-256 hash."""
    return db.execute(
        select(UploadedDocument).where(UploadedDocument.file_sha256 == file_sha256.lower())
    ).scalar_one_or_none()


def record_sha256_duplicate_upload_event(
    db: Session,
    *,
    existing_invoice: Invoice,
    actor_id: Optional[int],
    actor_role_snapshot: str,
    file_sha256: str,
    original_filename: str,
) -> None:
    """Append an audit_events record when an identical SHA-256 file is re-uploaded."""
    append_audit_event(
        db,
        action="DUPLICATE_SHA256_UPLOAD_ATTEMPT",
        entity_type="invoice",
        entity_id=str(existing_invoice.id),
        invoice_id=existing_invoice.id,
        actor_id=actor_id,
        actor_role_snapshot=actor_role_snapshot,
        reason="Exact SHA-256 duplicate PDF re-upload returned existing invoice record.",
        after_json={
            "file_sha256": file_sha256,
            "original_filename": original_filename,
            "existing_invoice_id": existing_invoice.id,
            "existing_status": existing_invoice.status,
        },
    )


def load_vendor_snapshot(
    db: Session,
    *,
    vendor_id: Optional[int] = None,
    gstin: Optional[str] = None,
    name: Optional[str] = None,
) -> Optional[VendorSnapshot]:
    """Retrieve vendor master snapshot by ID, GSTIN, or exact name (case-insensitive)."""
    row: Optional[Vendor] = None
    if vendor_id is not None:
        row = db.get(Vendor, vendor_id)
    if row is None and gstin:
        row = db.execute(
            select(Vendor).where(func.upper(Vendor.gstin) == gstin.strip().upper())
        ).scalar_one_or_none()
    if row is None and name:
        row = db.execute(
            select(Vendor).where(func.lower(Vendor.name) == name.strip().lower())
        ).scalar_one_or_none()
    if row is None:
        return None
    return VendorSnapshot(
        id=row.id,
        name=row.name,
        gstin=row.gstin,
        state_name=row.state_name,
        state_code=row.state_code,
        is_active=bool(row.is_active),
    )


def load_po_and_grn_snapshots(
    db: Session,
    po_number: Optional[str],
) -> tuple[Optional[PurchaseOrderSnapshot], tuple[DeliveryNoteSnapshot, ...]]:
    """Load Purchase Order (with lines) and linked Delivery Notes / GRNs."""
    if not po_number or not po_number.strip():
        return None, ()
    po_row = db.execute(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.lines))
        .where(PurchaseOrder.po_number == po_number.strip())
    ).scalar_one_or_none()
    if po_row is None:
        return None, ()

    dn_rows = db.execute(
        select(DeliveryNote)
        .options(selectinload(DeliveryNote.lines))
        .where(DeliveryNote.po_id == po_row.id)
    ).scalars().all()

    po_snap = PurchaseOrderSnapshot(
        id=po_row.id,
        po_number=po_row.po_number,
        vendor_id=po_row.vendor_id,
        po_date=po_row.po_date,
        total_before_gst=po_row.total_before_gst,
        bill_to_state_code=po_row.bill_to_state_code,
        ship_to_state_code=po_row.ship_to_state_code,
        status=po_row.status,
        lines=tuple(
            PoLineSnapshot(
                id=pl.id,
                line_no=pl.line_no,
                item_code=pl.item_code,
                item_name=pl.item_name,
                hsn_code=pl.hsn_code,
                qty_ordered=pl.qty_ordered,
                unit_price=pl.unit_price,
                gst_rate=pl.gst_rate,
            )
            for pl in sorted(po_row.lines, key=lambda x: x.line_no)
        ),
    )
    dn_snaps = tuple(
        DeliveryNoteSnapshot(
            id=dn.id,
            po_id=dn.po_id,
            dn_number=dn.dn_number,
            received_date=dn.received_date,
            lines=tuple(
                DnLineSnapshot(
                    id=dl.id,
                    po_line_id=dl.po_line_id,
                    item_code=dl.item_code,
                    item_name=dl.item_name,
                    qty_received=dl.qty_received,
                    qty_accepted=dl.qty_accepted,
                    remarks=dl.remarks,
                )
                for dl in dn.lines
            ),
        )
        for dn in dn_rows
    )
    return po_snap, dn_snaps


def load_hsn_rate_snapshots(db: Session) -> tuple[HsnRateSnapshot, ...]:
    """Load all HSN rate rows with effective dates for time-of-supply lookup."""
    rows = db.execute(select(HsnRate)).scalars().all()
    return tuple(
        HsnRateSnapshot(
            hsn_code=r.hsn_code,
            description=r.description,
            gst_rate=r.gst_rate,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
        )
        for r in rows
    )


def load_existing_invoice_snapshots(
    db: Session,
    *,
    vendor_id: Optional[int],
    po_id: Optional[int],
    file_sha256: Optional[str] = None,
) -> tuple[ExistingInvoiceSnapshot, ...]:
    """Load relevant existing invoices (same vendor, PO, or SHA-256) with active billed lines."""
    stmt = (
        select(Invoice)
        .options(selectinload(Invoice.document), selectinload(Invoice.lines))
    )
    filters = []
    if vendor_id is not None:
        filters.append(Invoice.vendor_id == vendor_id)
    if po_id is not None:
        filters.append(Invoice.po_id == po_id)
    if file_sha256:
        stmt = stmt.join(Invoice.document)
        filters.append(UploadedDocument.file_sha256 == file_sha256.lower())

    if not filters:
        return ()

    from sqlalchemy import or_

    rows = db.execute(stmt.where(or_(*filters))).scalars().unique().all()
    return tuple(
        ExistingInvoiceSnapshot(
            id=inv.id,
            file_sha256=inv.document.file_sha256 if inv.document else None,
            vendor_id=inv.vendor_id,
            invoice_number_raw=inv.invoice_number_raw,
            normalized_invoice_number=inv.normalized_invoice_number,
            invoice_date=inv.invoice_date,
            grand_total=inv.grand_total,
            status=inv.status,
            po_id=inv.po_id,
            billed_lines=tuple(
                PriorBilledLineSnapshot(
                    po_line_id=ln.matched_po_line_id,
                    item_code=ln.item_code,
                    item_name=ln.item_name,
                    qty=ln.qty,
                )
                for ln in inv.lines
                if ln.is_active and ln.line_type == "ITEM"
            ),
        )
        for inv in rows
    )


def persist_matching_run(
    db: Session,
    *,
    invoice: Invoice,
    result: MatchingEvaluationResult,
    trigger_type: str = "Initial",
    triggered_by: Optional[int] = None,
    extraction_attempt_id: Optional[int] = None,
) -> MatchingRun:
    """Persist a new versioned MatchingRun and its MatchingFindings, updating invoice pointers.

    Preserves all historical matching runs; never auto-approves an invoice.
    """
    if result.matching_run_status is None:
        raise ValueError("Cannot persist a MatchingRun for an Extraction Failed result.")

    if invoice.current_matching_run_id is not None:
        latest_ver = db.execute(
            select(MatchingRun.version_no)
            .where(MatchingRun.invoice_id == invoice.id)
            .order_by(MatchingRun.version_no.desc())
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()
        next_ver = (int(latest_ver) if latest_ver is not None else 0) + 1
    else:
        next_ver = 1

    run = MatchingRun(
        invoice_id=invoice.id,
        version_no=next_ver,
        extraction_attempt_id=extraction_attempt_id or invoice.current_extraction_attempt_id,
        triggered_by=triggered_by,
        trigger_type=trigger_type,
        is_preliminary=result.is_preliminary,
        resulting_status=result.matching_run_status,
        rules_version=result.rules_version,
        config_snapshot_json=result.config_snapshot.to_snapshot_dict(),
    )
    db.add(run)
    db.flush()

    # Load active line map upfront so line-scoped findings link to invoice_lines.id
    line_by_no = {
        ln.line_no: ln
        for ln in db.execute(
            select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id, InvoiceLine.is_active.is_(True))
        ).scalars().all()
    }

    for finding in result.findings:
        resolved_line_id = finding.invoice_line_id
        if resolved_line_id is None and finding.line_no is not None and finding.line_no in line_by_no:
            resolved_line_id = line_by_no[finding.line_no].id
        db.add(
            MatchingFinding(
                matching_run_id=run.id,
                invoice_id=invoice.id,
                invoice_line_id=resolved_line_id,
                finding_code=finding.finding_code,
                severity=finding.severity,
                is_overridable=finding.is_overridable,
                expected_value=finding.expected_value,
                actual_value=finding.actual_value,
                amount_impact=finding.amount_impact,
                explanation=finding.explanation,
                related_invoice_id=finding.related_invoice_id,
            )
        )

    for lm in result.line_matches:
        target_ln = line_by_no.get(lm.line_no)
        if target_ln is not None:
            target_ln.matched_po_line_id = lm.matched_po_line_id
            target_ln.match_confidence = lm.match_confidence

    invoice.current_matching_run_id = run.id
    invoice.is_preliminary = result.is_preliminary
    invoice.normalized_invoice_number = result.normalized_invoice_number
    invoice.status = result.matching_run_status
    db.flush()
    return run
