"""Versioned SQLAlchemy persistence for Stage 4 extraction attempts, field evidence, and lines."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models.invoices import (
    ExtractionAttempt,
    ExtractionFieldEvidence,
    Invoice,
    InvoiceLine,
)
from app.lifecycle.audit_service import append_audit_event
from app.schemas.extraction import PROMPT_VERSION, Stage4PipelineResult


def persist_extraction_result(
    db: Session,
    *,
    invoice: Invoice,
    result: Stage4PipelineResult,
    actor_id: Optional[int] = None,
    actor_role_snapshot: str = "SYSTEM",
    update_invoice_status: bool = True,
    defer_invoice_number_mutation: bool = False,
) -> ExtractionAttempt:
    """Persist a new ExtractionAttempt, field evidence, and versioned invoice lines.

    Concurrency & transaction contract:
    - Acquires SELECT ... FOR UPDATE on the parent Invoice row before reading
      max(attempt_no), max(version_no), or prior extraction state.
    - Caller owns transaction boundaries (commit/rollback); never calls db.commit().
    - Never overwrites/deletes historical ExtractionAttempts, ExtractionFieldEvidence,
      or historical InvoiceLines.
    - On failed re-extraction after an earlier successful attempt, records the new
      failed attempt + audit event while keeping current_extraction_attempt_id,
      active line versions, and invoice header/status pointing to the prior
      successful extraction.
    """
    locked_invoice = db.execute(
        select(Invoice)
        .where(Invoice.id == invoice.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    ).scalar_one()

    # Locking reads (.with_for_update() without aggregates) bypass stale REPEATABLE READ
    # MVCC snapshots if the caller read Invoice before entering persist_extraction_result.
    # Skip child FOR UPDATE scans only on untouched initial uploads (status=="Uploaded" and
    # current_extraction_attempt_id is None) so concurrent initial uploads never take
    # colliding InnoDB supremum gap locks, while prior failed or succeeded attempts still scan.
    had_prior_attempt = (
        locked_invoice.current_extraction_attempt_id is not None
        or locked_invoice.status != "Uploaded"
    )
    if had_prior_attempt:
        prior_attempts = db.execute(
            select(ExtractionAttempt)
            .where(ExtractionAttempt.invoice_id == locked_invoice.id)
            .order_by(ExtractionAttempt.attempt_no.desc())
            .with_for_update()
        ).scalars().all()
    else:
        prior_attempts = []
    prior_succeeded_attempt = next((a for a in prior_attempts if a.status == "Succeeded"), None)
    next_attempt_no = (int(prior_attempts[0].attempt_no) if prior_attempts else 0) + 1

    env = result.envelope
    attempt = ExtractionAttempt(
        invoice_id=locked_invoice.id,
        attempt_no=next_attempt_no,
        provider=env.provider if env else "pdf_validator",
        model_name=env.model_name if env else "pdfplumber",
        prompt_version=env.prompt_version if env else PROMPT_VERSION,
        status="Succeeded" if result.extraction_succeeded else "Failed",
        retry_count=env.retry_count if env else 0,
        prompt_tokens=env.prompt_tokens if env else None,
        completion_tokens=env.completion_tokens if env else None,
        latency_ms=env.latency_ms if env else None,
        raw_response_json=env.raw_response_json if env else None,
        error_message=result.error_message,
    )
    db.add(attempt)
    db.flush()

    if locked_invoice.document is not None and result.pdf_validation.page_count > 0:
        locked_invoice.document.page_count = result.pdf_validation.page_count

    if not result.extraction_succeeded:
        if prior_succeeded_attempt is None:
            # First-time extraction failure: point invoice to this failed attempt
            locked_invoice.current_extraction_attempt_id = attempt.id
            if update_invoice_status:
                locked_invoice.status = "Extraction Failed"
                locked_invoice.is_preliminary = True
        else:
            # Re-extraction failed after prior success: protect usable extraction & active lines
            if locked_invoice.current_extraction_attempt_id is None:
                locked_invoice.current_extraction_attempt_id = prior_succeeded_attempt.id

        append_audit_event(
            db,
            action="EXTRACTION_FAILED",
            entity_type="extraction_attempt",
            entity_id=str(attempt.id),
            invoice_id=locked_invoice.id,
            actor_id=actor_id,
            actor_role_snapshot=actor_role_snapshot,
            reason=result.error_message or "PDF extraction failed.",
            after_json={
                "attempt_no": next_attempt_no,
                "provider": attempt.provider,
                "model_name": attempt.model_name,
                "prompt_version": attempt.prompt_version,
                "failure_category": result.failure_category,
                "rejection_code": result.pdf_validation.rejection_code,
                "preserved_prior_attempt_id": (
                    prior_succeeded_attempt.id if prior_succeeded_attempt is not None else None
                ),
            },
        )
        db.flush()
        return attempt

    locked_invoice.current_extraction_attempt_id = attempt.id

    # Persist all field grounding records for this attempt
    if result.grounding is not None:
        for rec in result.grounding.records:
            db.add(
                ExtractionFieldEvidence(
                    extraction_attempt_id=attempt.id,
                    invoice_id=locked_invoice.id,
                    field_path=rec.field_path[:120],
                    extracted_value=rec.extracted_value,
                    page_number=rec.page_number,
                    supporting_quote=rec.supporting_quote,
                    grounding_status=rec.grounding_status,
                    label_proximity_passed=rec.label_proximity_passed,
                    confidence_score=rec.confidence_score,
                    is_human_corrected=False,
                )
            )

    # Locking read bypasses stale REPEATABLE READ snapshot for version_no too
    if had_prior_attempt:
        latest_line_ver = db.execute(
            select(InvoiceLine.version_no)
            .where(InvoiceLine.invoice_id == locked_invoice.id)
            .order_by(InvoiceLine.version_no.desc())
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()
        next_line_version = (int(latest_line_ver) if latest_line_ver is not None else 0) + 1
    else:
        next_line_version = 1

    if had_prior_attempt:
        db.execute(
            update(InvoiceLine)
            .where(InvoiceLine.invoice_id == locked_invoice.id, InvoiceLine.is_active.is_(True))
            .values(is_active=False)
        )

    for ln in result.validated_lines:
        # MySQL invoice_lines numeric columns are NOT NULL; fallback 0.00 only for
        # Needs Review unparsed lines where is_preliminary=True prohibits approval.
        db.add(
            InvoiceLine(
                invoice_id=locked_invoice.id,
                extraction_attempt_id=attempt.id,
                version_no=next_line_version,
                line_no=ln.line_no,
                line_type=ln.line_type,
                item_code=ln.item_code[:60] if ln.item_code else None,
                item_name=(ln.item_name or "UNSPECIFIED ITEM")[:255],
                hsn_code=ln.hsn_code[:8] if ln.hsn_code else None,
                qty=ln.qty if ln.qty is not None else Decimal("0.0000"),
                unit_price=ln.unit_price if ln.unit_price is not None else Decimal("0.0000"),
                gst_rate=ln.gst_rate if ln.gst_rate is not None else Decimal("0.00"),
                taxable_amount=ln.taxable_amount if ln.taxable_amount is not None else Decimal("0.00"),
                tax_amount=ln.tax_amount if ln.tax_amount is not None else Decimal("0.00"),
                line_total=ln.line_total if ln.line_total is not None else Decimal("0.00"),
                is_human_corrected=False,
                is_active=True,
            )
        )

    header = result.validated_header
    if header is not None:
        if not defer_invoice_number_mutation:
            locked_invoice.invoice_number_raw = header.invoice_number_raw[:80] if header.invoice_number_raw else None
            locked_invoice.normalized_invoice_number = (
                header.normalized_invoice_number[:80] if header.normalized_invoice_number else None
            )
        locked_invoice.invoice_date = header.invoice_date
        locked_invoice.po_ref_raw = header.po_ref_raw[:80] if header.po_ref_raw else None
        locked_invoice.supplier_gstin_raw = header.supplier_gstin_raw[:15] if header.supplier_gstin_raw else None
        locked_invoice.buyer_gstin_raw = header.buyer_gstin_raw[:15] if header.buyer_gstin_raw else None
        locked_invoice.place_of_supply = header.place_of_supply[:100] if header.place_of_supply else None
        locked_invoice.tax_type = header.tax_type
        locked_invoice.taxable_value = header.taxable_value
        locked_invoice.cgst_amount = header.cgst_amount
        locked_invoice.sgst_amount = header.sgst_amount
        locked_invoice.igst_amount = header.igst_amount
        locked_invoice.round_off_amount = header.round_off_amount
        locked_invoice.grand_total = header.grand_total

    locked_invoice.is_preliminary = result.is_preliminary
    if update_invoice_status:
        # MySQL INVOICE_STATUS_ENUM transitions from Extracting -> Needs Review (if ungrounded)
        # or remains Extracting while handed off to Stage 3 matching.
        locked_invoice.status = "Needs Review" if result.recommended_status == "Needs Review" else "Extracting"

    append_audit_event(
        db,
        action="EXTRACTION_SUCCEEDED",
        entity_type="extraction_attempt",
        entity_id=str(attempt.id),
        invoice_id=locked_invoice.id,
        actor_id=actor_id,
        actor_role_snapshot=actor_role_snapshot,
        reason="Structured extraction and deterministic PDF grounding completed.",
        after_json={
            "attempt_no": next_attempt_no,
            "line_version_no": next_line_version,
            "provider": attempt.provider,
            "model_name": attempt.model_name,
            "prompt_version": attempt.prompt_version,
            "recommended_status": result.recommended_status,
            "is_preliminary": result.is_preliminary,
            "verified_count": result.grounding.verified_count if result.grounding else 0,
            "failed_count": result.grounding.failed_count if result.grounding else 0,
            "missing_count": result.grounding.missing_count if result.grounding else 0,
        },
    )
    db.flush()
    return attempt
