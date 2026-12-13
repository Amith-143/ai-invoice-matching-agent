"""SQLAlchemy repository for invoice retrieval, locks, overrides, corrections, and audit logs."""

from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models.audit import AuditEvent
from app.db.models.invoices import (
    BlockerOverride,
    ExtractionAttempt,
    ExtractionFieldEvidence,
    FieldCorrection,
    Invoice,
    InvoiceLine,
    MatchingFinding,
    MatchingRun,
    UploadedDocument,
)
from app.db.models.masters import PurchaseOrder, Vendor


def lock_invoice(db: Session, invoice_id: int) -> Optional[Invoice]:
    """Acquire SELECT ... FOR UPDATE on a single Invoice row."""
    return db.execute(
        select(Invoice)
        .options(selectinload(Invoice.document))
        .where(Invoice.id == invoice_id)
        .with_for_update()
    ).scalar_one_or_none()


def lock_purchase_order_for_approval(db: Session, po_id: int) -> Optional[PurchaseOrder]:
    """Acquire pessimistic SELECT ... FOR UPDATE on PO header and lines before cumulative approval check."""
    po = db.execute(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.lines))
        .where(PurchaseOrder.id == po_id)
        .with_for_update()
    ).scalar_one_or_none()
    if po is not None and po.lines:
        # Touch/lock ordered po_lines explicitly
        _ = db.execute(
            select(PurchaseOrder.id)
            .where(PurchaseOrder.id == po_id)
            .with_for_update()
        ).scalar_one_or_none()
    return po


def lock_approved_invoices_for_po(
    db: Session,
    *,
    po_id: int,
    exclude_invoice_id: Optional[int] = None,
) -> list[Invoice]:
    """Lock and perform a current read of already-Approved invoices for cumulative billing recheck."""
    stmt = (
        select(Invoice)
        .options(selectinload(Invoice.document), selectinload(Invoice.lines))
        .where(Invoice.po_id == po_id, Invoice.status == "Approved")
    )
    if exclude_invoice_id is not None:
        stmt = stmt.where(Invoice.id != exclude_invoice_id)
    return list(db.execute(stmt.with_for_update()).scalars().unique().all())


def find_registered_invoice_by_business_key(
    db: Session,
    *,
    vendor_id: int,
    normalized_invoice_number: str,
    exclude_invoice_id: Optional[int] = None,
    for_update: bool = False,
) -> Optional[Invoice]:
    """Find an existing registered invoice holding (vendor_id, normalized_invoice_number)."""
    stmt = select(Invoice).where(
        Invoice.vendor_id == vendor_id,
        Invoice.normalized_invoice_number == normalized_invoice_number,
        Invoice.status.notin_(("Extraction Failed", "Duplicate")),
    )
    if exclude_invoice_id is not None:
        stmt = stmt.where(Invoice.id != exclude_invoice_id)
    if for_update:
        stmt = stmt.with_for_update()
    return db.execute(stmt).scalar_one_or_none()


def list_invoices_paginated(
    db: Session,
    *,
    only_uploaded_by: Optional[int] = None,
    status: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    invoice_number: Optional[str] = None,
    vendor_id: Optional[int] = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[Invoice, Optional[str]]], int]:
    """List invoices matching RBAC visibility scope and filters with deterministic ordering."""
    filters = []
    if only_uploaded_by is not None:
        filters.append(Invoice.uploaded_by == only_uploaded_by)
    if status:
        filters.append(Invoice.status == status)
    if date_from is not None:
        filters.append(Invoice.invoice_date >= date_from)
    if date_to is not None:
        filters.append(Invoice.invoice_date <= date_to)
    if vendor_id is not None:
        filters.append(Invoice.vendor_id == vendor_id)
    if invoice_number:
        term = f"%{invoice_number.strip()}%"
        filters.append(
            Invoice.invoice_number_raw.ilike(term) | Invoice.normalized_invoice_number.ilike(term)
        )

    count_stmt = select(func.count(Invoice.id)).where(*filters)
    total = int(db.execute(count_stmt).scalar_one())

    stmt = (
        select(Invoice, Vendor.name)
        .outerjoin(Vendor, Invoice.vendor_id == Vendor.id)
        .where(*filters)
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = list(db.execute(stmt).all())
    return [(row[0], row[1]) for row in rows], total


def get_invoice_with_relations(db: Session, invoice_id: int) -> Optional[Invoice]:
    """Load an invoice with document, active/all lines, and matching runs/findings."""
    return db.execute(
        select(Invoice)
        .options(
            selectinload(Invoice.document),
            selectinload(Invoice.lines),
            selectinload(Invoice.matching_runs).selectinload(MatchingRun.findings),
        )
        .where(Invoice.id == invoice_id)
    ).scalar_one_or_none()


def get_overrides_by_finding_ids(
    db: Session,
    finding_ids: list[int],
) -> dict[int, BlockerOverride]:
    """Load BlockerOverride rows mapped by matching_finding_id."""
    if not finding_ids:
        return {}
    rows = db.execute(
        select(BlockerOverride).where(BlockerOverride.matching_finding_id.in_(finding_ids))
    ).scalars().all()
    return {row.matching_finding_id: row for row in rows}


def get_evidence_for_attempt(
    db: Session,
    *,
    invoice_id: int,
    extraction_attempt_id: int,
) -> list[ExtractionFieldEvidence]:
    """Load all ExtractionFieldEvidence rows for a given extraction attempt."""
    return list(
        db.execute(
            select(ExtractionFieldEvidence)
            .where(
                ExtractionFieldEvidence.invoice_id == invoice_id,
                ExtractionFieldEvidence.extraction_attempt_id == extraction_attempt_id,
            )
            .order_by(ExtractionFieldEvidence.id.asc())
        ).scalars().all()
    )


def get_corrections_for_invoice(db: Session, invoice_id: int) -> list[FieldCorrection]:
    """Load chronological FieldCorrection history for an invoice."""
    return list(
        db.execute(
            select(FieldCorrection)
            .where(FieldCorrection.invoice_id == invoice_id)
            .order_by(FieldCorrection.created_at.asc(), FieldCorrection.id.asc())
        ).scalars().all()
    )


def get_extraction_attempts_for_invoice(db: Session, invoice_id: int) -> list[ExtractionAttempt]:
    """Load all extraction attempts ordered by attempt_no descending."""
    return list(
        db.execute(
            select(ExtractionAttempt)
            .where(ExtractionAttempt.invoice_id == invoice_id)
            .order_by(ExtractionAttempt.attempt_no.desc())
        ).scalars().all()
    )


def get_matching_runs_for_invoice(db: Session, invoice_id: int) -> list[MatchingRun]:
    """Load all versioned matching runs with findings ordered by version_no descending."""
    return list(
        db.execute(
            select(MatchingRun)
            .options(selectinload(MatchingRun.findings))
            .where(MatchingRun.invoice_id == invoice_id)
            .order_by(MatchingRun.version_no.desc())
        ).scalars().unique().all()
    )


def get_audit_events_paginated(
    db: Session,
    *,
    invoice_id: Optional[int] = None,
    action: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[AuditEvent], int]:
    """Load hash-chained audit events ordered by sequence_no descending."""
    filters = []
    if invoice_id is not None:
        filters.append(AuditEvent.invoice_id == invoice_id)
    if action:
        filters.append(AuditEvent.action == action.strip())

    total = int(db.execute(select(func.count(AuditEvent.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(AuditEvent)
            .where(*filters)
            .order_by(AuditEvent.sequence_no.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars().all()
    )
    return rows, total


def get_document_by_invoice_id(db: Session, invoice_id: int) -> Optional[tuple[Invoice, UploadedDocument]]:
    """Fetch (Invoice, UploadedDocument) pair without loading line/run bloat."""
    row = db.execute(
        select(Invoice, UploadedDocument)
        .join(UploadedDocument, Invoice.document_id == UploadedDocument.id)
        .where(Invoice.id == invoice_id)
    ).one_or_none()
    if row is None:
        return None
    return row[0], row[1]
