"""Stage 5 invoice lifecycle orchestration, retrieval, correction, override, and decision services."""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.auth.dependencies import (
    can_perform_reviewer_action,
    can_view_invoice_record,
    ensure_not_self_approval,
)
from app.auth.service import AuthContext, AuthError
from app.core.config import Settings
from app.core.decimal_utils import (
    MAX_GST_RATE,
    MAX_QUANTITY,
    MAX_UNIT_PRICE,
    MIN_GST_RATE,
    FinancialValueError,
    normalize_invoice_number,
    parse_decimal,
    quantize_currency,
    quantize_qty_or_price,
)
from app.core.security import sha256_hex
from app.db.base import utc_now
from app.db.models.audit import AuditChainState, AuditEvent
from app.db.models.auth import User, UserSession
from app.db.models.masters import DeliveryNote, PurchaseOrder
from app.db.retry import run_with_deadlock_retry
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
from app.db.repositories.extraction_repository import persist_extraction_result
from app.db.repositories.invoice_repository import (
    find_registered_invoice_by_business_key,
    get_audit_events_paginated,
    get_corrections_for_invoice,
    get_document_by_invoice_id,
    get_evidence_for_attempt,
    get_extraction_attempts_for_invoice,
    get_invoice_with_relations,
    get_matching_runs_for_invoice,
    get_overrides_by_finding_ids,
    list_invoices_paginated,
    lock_approved_invoices_for_po,
    lock_invoice,
    lock_purchase_order_for_approval,
)
from app.db.repositories.matching_repository import (
    find_existing_document_by_sha256,
    load_existing_invoice_snapshots,
    load_hsn_rate_snapshots,
    load_po_and_grn_snapshots,
    load_tolerance_config,
    load_vendor_snapshot,
    persist_matching_run,
    record_sha256_duplicate_upload_event,
)
from app.extraction.grounding import GSTIN_FORMAT_RE, parse_flexible_date
from app.extraction.llm_adapter import BaseExtractor
from app.extraction.pdf_reader import read_pdf_bytes
from app.extraction.pdf_validator import precheck_pdf_bytes
from app.extraction.pipeline import run_extraction_pipeline
from app.lifecycle.audit_service import append_audit_event
from app.lifecycle.state_machine import WorkflowError, ensure_not_terminal, validate_transition
from app.lifecycle.storage import delete_stored_pdf, read_stored_pdf_bytes, store_pdf_bytes
from app.matching.contracts import (
    BuyerContext,
    ExistingInvoiceSnapshot,
    GroundingState,
    InvoiceLineInput,
    InvoiceMatchInput,
    MatchingEvaluationResult,
    PriorBilledLineSnapshot,
)
from app.matching.duplicate_rules import safe_normalize_invoice_number
from app.matching.engine import evaluate_invoice_matching
from app.matching.item_identity import (
    compute_name_similarity_score,
    normalize_item_code,
    resolve_invoice_line_to_po,
)
from app.schemas.extraction import PROMPT_VERSION
from app.schemas.invoice_api import (
    ApplyCorrectionsRequest,
    AuditEventDto,
    AuditLogListResponse,
    BlockerOverrideDto,
    CorrectionResponse,
    DecisionResponse,
    DuplicateSummaryDto,
    ExtractionAttemptDto,
    FieldCorrectionHistoryDto,
    FieldEvidenceDto,
    FindingsSummaryDto,
    InvoiceDetailDto,
    InvoiceExtractionStatusResponse,
    InvoiceLineDto,
    InvoiceListItemDto,
    InvoiceListResponse,
    InvoiceEvidenceResponse,
    InvoiceUploadResponse,
    LineCandidateMatchesDto,
    MatchingFindingDto,
    MatchingRunDto,
    MatchingRunsResponse,
    OverrideResponse,
    RapidFuzzCandidateDto,
    ReprocessResponse,
    UploadedDocumentSummaryDto,
)

logger = logging.getLogger(__name__)

NEEDS_REVIEW_FINDING_CODES = frozenset(
    {
        "PRELIMINARY_UNVERIFIED",
        "VENDOR_NOT_FOUND",
        "SUPPLIER_INACTIVE",
        "UNSUPPORTED_CHARGE",
        "AMBIGUOUS_TAX_FACTS",
        "AMBIGUOUS_ITEM_MATCH",
        "FUZZY_ITEM_CANDIDATE",
        "ITEM_HSN_PO_MISMATCH",
        "ITEM_DESCRIPTION_MISMATCH",
        "HSN_MISSING",
        "MISSING_GRAND_TOTAL",
        "POSSIBLE_DUPLICATE",
        "POSSIBLE_DUPLICATE_AMBIGUOUS",
    }
)

CRITICAL_HEADER_PATHS = (
    "header.supplier_name",
    "header.supplier_gstin",
    "header.invoice_number",
    "header.invoice_date",
    "header.taxable_value",
    "header.grand_total",
)

LINE_PATH_RE = re.compile(r"^lines\[(\d+)\]\.([a-zA-Z0-9_]+)$")

SUPPORTED_HEADER_CORRECTION_FIELDS = frozenset(
    {
        "header.supplier_name",
        "header.supplier_gstin",
        "header.buyer_gstin",
        "header.invoice_number",
        "header.invoice_date",
        "header.supply_date",
        "header.po_reference",
        "header.place_of_supply",
        "header.tax_type",
        "header.taxable_value",
        "header.cgst_amount",
        "header.sgst_amount",
        "header.igst_amount",
        "header.round_off_amount",
        "header.grand_total",
    }
)

SUPPORTED_LINE_CORRECTION_FIELDS = frozenset(
    {
        "line_type",
        "item_code",
        "description",
        "item_name",
        "hsn_code",
        "qty",
        "unit_price",
        "gst_rate",
        "taxable_amount",
        "tax_amount",
        "line_total",
        "matched_po_line_id",
        "is_explicit_round_off_label",
    }
)


def _role_snapshot(auth_ctx: AuthContext) -> str:
    return ",".join(sorted(auth_ctx.roles)) or "NONE"


def _snapshot_auth_context(auth_ctx: AuthContext) -> AuthContext:
    """Create a transient AuthContext snapshot so session rollback/close never expires user attributes."""
    raw_user = auth_ctx.user
    raw_session = getattr(auth_ctx, "session", None)
    user_snap = User(
        id=int(raw_user.id),
        username=str(getattr(raw_user, "username", "")),
        email=str(getattr(raw_user, "email", "")),
        password_hash="",
        is_active=bool(getattr(raw_user, "is_active", True)),
    )
    if raw_session is not None:
        now = utc_now()
        sess_snap = UserSession(
            id=str(getattr(raw_session, "id", "")),
            user_id=int(raw_user.id),
            csrf_token_hash=str(getattr(raw_session, "csrf_token_hash", "")),
            expires_at=getattr(raw_session, "expires_at", now),
            last_seen_at=getattr(raw_session, "last_seen_at", now),
            revoked_at=getattr(raw_session, "revoked_at", None),
        )
    else:
        sess_snap = raw_session  # type: ignore[assignment]
    return AuthContext(
        user=user_snap,
        roles=frozenset(auth_ctx.roles),
        session=sess_snap,
        csrf_token=str(getattr(auth_ctx, "csrf_token", "")),
    )


def _require_service_role(auth_ctx: AuthContext, *allowed_roles: str) -> None:
    """Independently enforce RBAC role membership inside the service layer."""
    allowed_set = frozenset(allowed_roles)
    if not auth_ctx.roles.intersection(allowed_set):
        raise AuthError(
            403,
            "INSUFFICIENT_ROLE",
            f"Requires one of roles: {', '.join(sorted(allowed_set))}.",
            details={"required_roles": sorted(allowed_set)},
        )


def _authorize_reprocess(auth_ctx: AuthContext, invoice: Invoice) -> None:
    """Enforce Uploader (Extraction Failed own-upload only) vs Reviewer (!= uploader) reprocess rules."""
    ensure_not_terminal(invoice.status, action="reprocess")

    is_reviewer = "Reviewer" in auth_ctx.roles
    is_uploader = "Uploader" in auth_ctx.roles

    if invoice.status == "Extraction Failed":
        if is_reviewer and invoice.uploaded_by != auth_ctx.user.id:
            return
        if is_uploader and invoice.uploaded_by == auth_ctx.user.id:
            return
        if is_reviewer and invoice.uploaded_by == auth_ctx.user.id and not is_uploader:
            raise AuthError(
                403,
                "SELF_APPROVAL_FORBIDDEN",
                "Reviewer cannot reprocess their own uploaded invoice without Uploader ownership permission.",
            )
        raise AuthError(
            403,
            "INSUFFICIENT_ROLE",
            "Only the owning Uploader or a non-uploading Reviewer may reprocess this failed invoice.",
        )

    _require_service_role(auth_ctx, "Reviewer")
    ensure_not_self_approval(uploaded_by=invoice.uploaded_by, actor_user_id=auth_ctx.user.id)


def _sanitize_original_filename(filename: Optional[str]) -> str:
    """Strip directory components and control characters from client filename metadata."""
    base = (filename or "uploaded.pdf").replace("\\", "/").split("/")[-1].strip()
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", base)
    return (cleaned or "uploaded.pdf")[:255]


def _summarize_findings(
    findings: list[MatchingFinding],
    overrides_by_finding: dict[int, BlockerOverride],
) -> FindingsSummaryDto:
    blockers = 0
    overridden = 0
    warnings = 0
    info = 0
    for f in findings:
        if f.severity == "Blocker":
            blockers += 1
            if f.id in overrides_by_finding:
                overridden += 1
        elif f.severity == "Warning":
            warnings += 1
        else:
            info += 1
    return FindingsSummaryDto(
        blockers=blockers,
        unresolved_blockers=max(0, blockers - overridden),
        overridden_blockers=overridden,
        warnings=warnings,
        info=info,
    )


def _load_findings_summary_for_invoice(db: Session, invoice: Invoice) -> FindingsSummaryDto:
    if invoice.current_matching_run_id is None:
        return FindingsSummaryDto()
    run = db.get(MatchingRun, invoice.current_matching_run_id)
    if run is None:
        return FindingsSummaryDto()
    findings = list(run.findings)
    overrides = get_overrides_by_finding_ids(db, [f.id for f in findings])
    return _summarize_findings(findings, overrides)


def _compute_effective_status_from_run(
    *,
    is_preliminary: bool,
    findings: list[MatchingFinding],
    overrides_by_finding: dict[int, BlockerOverride],
) -> str:
    """Re-evaluate invoice status from persisted findings and active BlockerOverrides."""
    if any(f.finding_code == "CONFIRMED_DUPLICATE" for f in findings):
        return "Duplicate"
    if is_preliminary or any(f.finding_code in NEEDS_REVIEW_FINDING_CODES for f in findings):
        return "Needs Review"
    unresolved_blockers = [
        f for f in findings if f.severity == "Blocker" and f.id not in overrides_by_finding
    ]
    if unresolved_blockers:
        return "Flagged"
    return "Matched"


def _build_match_input_from_db(
    db: Session,
    *,
    invoice: Invoice,
    evidence_rows: list[ExtractionFieldEvidence],
    lines: list[InvoiceLine],
    pending_invoice_number_raw: Optional[str] = None,
) -> InvoiceMatchInput:
    """Construct Stage 3 InvoiceMatchInput cleanly from persisted SQLAlchemy models."""
    grounding_statuses: dict[str, GroundingState] = {}
    evidence_map: dict[str, ExtractionFieldEvidence] = {}
    for ev in evidence_rows:
        grounding_statuses[ev.field_path] = ev.grounding_status  # type: ignore[assignment]
        evidence_map[ev.field_path] = ev

    supply_date_val = None
    sd_ev = evidence_map.get("header.supply_date")
    if sd_ev and sd_ev.extracted_value:
        parsed_sd, sd_err = parse_flexible_date(sd_ev.extracted_value)
        if not sd_err:
            supply_date_val = parsed_sd

    supplier_name_val = None
    sn_ev = evidence_map.get("header.supplier_name")
    if sn_ev and sn_ev.extracted_value:
        supplier_name_val = sn_ev.extracted_value

    active_lines = sorted((ln for ln in lines if ln.is_active), key=lambda x: x.line_no)
    match_lines: list[InvoiceLineInput] = []
    for ln in active_lines:
        is_ro = ln.line_type == "ROUND_OFF"
        ro_ev = evidence_map.get(f"lines[{ln.line_no}].is_explicit_round_off_label")
        ro_flag = True if (ro_ev and ro_ev.extracted_value == "true") else is_ro
        confirm_ev = evidence_map.get(f"lines[{ln.line_no}].matched_po_line_id")
        explicit_po_line_id = (
            ln.matched_po_line_id
            if (
                ln.matched_po_line_id is not None
                and confirm_ev is not None
                and confirm_ev.grounding_status == "HumanConfirmed"
                and confirm_ev.extracted_value == str(ln.matched_po_line_id)
            )
            else None
        )
        match_lines.append(
            InvoiceLineInput(
                line_no=ln.line_no,
                line_type=ln.line_type,  # type: ignore[arg-type]
                item_code=ln.item_code,
                item_name=ln.item_name,
                hsn_code=ln.hsn_code,
                qty=ln.qty,
                unit_price=ln.unit_price,
                gst_rate=ln.gst_rate,
                taxable_amount=ln.taxable_amount,
                tax_amount=ln.tax_amount,
                line_total=ln.line_total,
                is_explicit_round_off_label=ro_flag,
                db_line_id=ln.id,
                confirmed_po_line_id=explicit_po_line_id,
            )
        )

    return InvoiceMatchInput(
        invoice_id=invoice.id,
        file_sha256=invoice.document.file_sha256 if invoice.document else None,
        invoice_number_raw=(
            pending_invoice_number_raw
            if pending_invoice_number_raw is not None
            else invoice.invoice_number_raw
        ),
        invoice_date=invoice.invoice_date,
        supply_date=supply_date_val,
        payment_date=None,
        po_ref_raw=invoice.po_ref_raw,
        supplier_name_raw=supplier_name_val,
        supplier_gstin_raw=invoice.supplier_gstin_raw,
        buyer_gstin_raw=invoice.buyer_gstin_raw,
        place_of_supply=invoice.place_of_supply,
        tax_type=invoice.tax_type or "UNKNOWN",  # type: ignore[arg-type]
        taxable_value=invoice.taxable_value,
        cgst_amount=invoice.cgst_amount,
        sgst_amount=invoice.sgst_amount,
        igst_amount=invoice.igst_amount,
        round_off_amount=invoice.round_off_amount,
        grand_total=invoice.grand_total,
        lines=tuple(match_lines),
        extraction_succeeded=True,
        extraction_error=None,
        has_ungrounded_critical_fields=bool(invoice.is_preliminary),
        field_grounding_statuses=grounding_statuses,
    )


def _execute_matching_and_persist(
    db: Session,
    *,
    invoice: Invoice,
    match_input: InvoiceMatchInput,
    trigger_type: str,
    actor_id: Optional[int],
    actor_role_snapshot: str,
    settings: Settings,
) -> tuple[MatchingRun, MatchingEvaluationResult]:
    """Run deterministic Stage 3 matching and persist versioned run safely under duplicate races."""
    vendor = load_vendor_snapshot(
        db,
        gstin=match_input.supplier_gstin_raw,
        name=match_input.supplier_name_raw,
    )
    po, delivery_notes = load_po_and_grn_snapshots(db, match_input.po_ref_raw)
    hsn_rates = load_hsn_rate_snapshots(db)
    tol_config = load_tolerance_config(db, settings)
    existing_invoices = load_existing_invoice_snapshots(
        db,
        vendor_id=vendor.id if vendor else None,
        po_id=po.id if po else None,
        file_sha256=match_input.file_sha256,
    )

    eval_result = evaluate_invoice_matching(
        invoice=match_input,
        vendor=vendor,
        po=po,
        delivery_notes=delivery_notes,
        hsn_rates=hsn_rates,
        existing_invoices=existing_invoices,
        config=tol_config,
        buyer=BuyerContext(),
    )

    if (
        vendor is not None
        and eval_result.normalized_invoice_number
        and eval_result.matching_run_status not in ("Duplicate", "Extraction Failed")
    ):
        # Acquire the singleton AuditChainState lock (same global lock hierarchy: Invoice -> AuditChainState)
        # before writing canonical_registry_key so two concurrent transactions cannot hit an InnoDB
        # unique-index insert-intention deadlock (1213), while preserving savepoint + IntegrityError recovery.
        db.execute(
            select(AuditChainState.id).where(AuditChainState.id == 1).with_for_update()
        ).scalar_one_or_none()

    try:
        with db.begin_nested():
            invoice.vendor_id = vendor.id if vendor else None
            invoice.po_id = po.id if po else None
            if eval_result.matching_run_status is not None:
                invoice.status = eval_result.matching_run_status
            invoice.is_preliminary = eval_result.is_preliminary
            invoice.invoice_number_raw = (
                match_input.invoice_number_raw[:80]
                if match_input.invoice_number_raw
                else None
            )
            invoice.normalized_invoice_number = eval_result.normalized_invoice_number
            run = persist_matching_run(
                db,
                invoice=invoice,
                result=eval_result,
                trigger_type=trigger_type,
                triggered_by=actor_id,
                extraction_attempt_id=invoice.current_extraction_attempt_id,
            )
            db.flush()
    except IntegrityError as exc:
        # Handle concurrent upload race hitting UNIQUE(canonical_registry_key)
        if "uq_invoices_canonical_registry_key" not in str(exc) or vendor is None or not eval_result.normalized_invoice_number:
            raise
        # After nested savepoint rollback, use a locking current read (FOR UPDATE) so InnoDB
        # sees the concurrently committed winner row even under REPEATABLE READ snapshots.
        winner = find_registered_invoice_by_business_key(
            db,
            vendor_id=vendor.id,
            normalized_invoice_number=eval_result.normalized_invoice_number,
            exclude_invoice_id=invoice.id,
            for_update=True,
        )
        if winner is None:
            raise
        race_snapshot = ExistingInvoiceSnapshot(
            id=winner.id,
            file_sha256=None,
            vendor_id=winner.vendor_id,
            invoice_number_raw=winner.invoice_number_raw,
            normalized_invoice_number=winner.normalized_invoice_number,
            invoice_date=winner.invoice_date,
            grand_total=winner.grand_total,
            status=winner.status,
            po_id=winner.po_id,
            billed_lines=(),
        )
        eval_result = evaluate_invoice_matching(
            invoice=match_input,
            vendor=vendor,
            po=po,
            delivery_notes=delivery_notes,
            hsn_rates=hsn_rates,
            existing_invoices=existing_invoices + (race_snapshot,),
            config=tol_config,
            buyer=BuyerContext(),
        )
        invoice.vendor_id = vendor.id
        invoice.po_id = po.id if po else None
        if eval_result.matching_run_status is not None:
            invoice.status = eval_result.matching_run_status
        invoice.is_preliminary = eval_result.is_preliminary
        invoice.invoice_number_raw = (
            match_input.invoice_number_raw[:80]
            if match_input.invoice_number_raw
            else None
        )
        invoice.normalized_invoice_number = eval_result.normalized_invoice_number
        run = persist_matching_run(
            db,
            invoice=invoice,
            result=eval_result,
            trigger_type=trigger_type,
            triggered_by=actor_id,
            extraction_attempt_id=invoice.current_extraction_attempt_id,
        )

    append_audit_event(
        db,
        action="MATCHING_COMPLETED",
        entity_type="matching_run",
        entity_id=str(run.id),
        invoice_id=invoice.id,
        actor_id=actor_id,
        actor_role_snapshot=actor_role_snapshot,
        reason=f"Deterministic three-way matching completed ({trigger_type}).",
        after_json={
            "matching_run_id": run.id,
            "version_no": run.version_no,
            "trigger_type": trigger_type,
            "resulting_status": run.resulting_status,
            "is_preliminary": run.is_preliminary,
            "findings_count": len(eval_result.findings),
        },
    )
    db.flush()
    return run, eval_result


def _safe_extract_attempt_no(db: Session, invoice: Invoice) -> Optional[int]:
    if invoice.current_extraction_attempt_id is None:
        return None
    att = db.get(ExtractionAttempt, invoice.current_extraction_attempt_id)
    return att.attempt_no if att is not None else None


def _safe_matching_run_version(db: Session, invoice: Invoice) -> Optional[int]:
    if invoice.current_matching_run_id is None:
        return None
    mr = db.get(MatchingRun, invoice.current_matching_run_id)
    return mr.version_no if mr is not None else None


def upload_and_process_invoice(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    raw_bytes: bytes,
    filename: Optional[str],
    content_type: Optional[str],
    extractor: Optional[BaseExtractor] = None,
    session_factory: Optional[sessionmaker[Session]] = None,
) -> tuple[InvoiceUploadResponse, bool]:
    """Upload PDF, deduplicate SHA-256 safely, run extraction + matching, and commit.

    Decomposes initial upload registration and post-extraction matching persistence into
    distinct bounded deadlock-retry transaction units so external PDF/LLM work never reruns
    on DB Error 1213 and committed uploads are never duplicated.
    Returns (InvoiceUploadResponse, is_new_created_201).
    """
    _require_service_role(auth_ctx, "Uploader")
    safe_auth = _snapshot_auth_context(auth_ctx)
    safe_name = _sanitize_original_filename(filename)

    precheck_failure = precheck_pdf_bytes(
        raw_bytes,
        filename=safe_name,
        content_type=content_type,
        settings=settings,
    )
    if precheck_failure is not None:
        raise WorkflowError(
            422,
            "UNSUPPORTED_PDF",
            precheck_failure.rejection_reason or "Uploaded file failed PDF validation.",
            details={"rejection_code": precheck_failure.rejection_code},
        )

    file_sha = sha256_hex(raw_bytes)
    normalized_mime = (content_type or "application/pdf").split(";")[0].strip().lower()[:100]
    cached_pdf_val: dict[str, Any] = {}

    def _tx_upload_or_dedupe(tx_db: Session) -> tuple[str, Any]:
        existing_doc = find_existing_document_by_sha256(tx_db, file_sha)
        if existing_doc is not None and existing_doc.invoices:
            existing_inv = max(existing_doc.invoices, key=lambda x: x.id)
            if existing_inv.status == "Extraction Failed" and existing_inv.uploaded_by == safe_auth.user.id:
                tx_db.rollback()
                return ("reprocess_failed", existing_inv.id)

            record_sha256_duplicate_upload_event(
                tx_db,
                existing_invoice=existing_inv,
                actor_id=safe_auth.user.id,
                actor_role_snapshot=_role_snapshot(safe_auth),
                file_sha256=file_sha,
                original_filename=safe_name,
            )
            tx_db.commit()
            summary = (
                _load_findings_summary_for_invoice(tx_db, existing_inv)
                if can_view_invoice_record(safe_auth, uploaded_by=existing_inv.uploaded_by)
                else FindingsSummaryDto()
            )
            return (
                "done",
                (
                    InvoiceUploadResponse(
                        invoice_id=existing_inv.id,
                        deduplicated=True,
                        status=existing_inv.status,
                        is_preliminary=bool(existing_inv.is_preliminary),
                        file_sha256=file_sha,
                        extraction_attempt_no=_safe_extract_attempt_no(tx_db, existing_inv),
                        matching_run_version=_safe_matching_run_version(tx_db, existing_inv),
                        findings_summary=summary,
                        message=f"Exact SHA-256 duplicate of existing invoice #{existing_inv.id}.",
                    ),
                    False,
                ),
            )

        if "pdf_val" not in cached_pdf_val:
            # Validate actual PDF readability/security once outside DB locks before persisting
            _pdf_doc, parsed_val = read_pdf_bytes(
                raw_bytes,
                filename=safe_name,
                content_type=content_type,
                settings=settings,
            )
            if not parsed_val.is_valid:
                raise WorkflowError(
                    422,
                    "UNSUPPORTED_PDF",
                    parsed_val.rejection_reason or "PDF document could not be validated cleanly.",
                    details={"rejection_code": parsed_val.rejection_code},
                )
            cached_pdf_val["pdf_val"] = parsed_val
        pdf_val = cached_pdf_val["pdf_val"]

        storage_key, created_new_file = store_pdf_bytes(settings, file_sha256=file_sha, raw_bytes=raw_bytes)

        def _cleanup_unmanaged_new_file() -> None:
            if not created_new_file:
                return
            try:
                still_owned = find_existing_document_by_sha256(tx_db, file_sha) is not None
            except Exception:
                still_owned = False
            if not still_owned:
                delete_stored_pdf(settings, storage_key)

        doc_row = UploadedDocument(
            file_sha256=file_sha,
            original_filename=safe_name,
            storage_path=storage_key,
            mime_type=normalized_mime or "application/pdf",
            file_size_bytes=len(raw_bytes),
            page_count=pdf_val.page_count,
            uploaded_by=safe_auth.user.id,
        )
        try:
            tx_db.add(doc_row)
            tx_db.flush()
        except IntegrityError as exc:
            # Lost SHA-256 race or unexpected integrity constraint error
            tx_db.rollback()
            winner_doc = find_existing_document_by_sha256(tx_db, file_sha)
            if winner_doc is not None and winner_doc.invoices:
                winner_inv = max(winner_doc.invoices, key=lambda x: x.id)
                record_sha256_duplicate_upload_event(
                    tx_db,
                    existing_invoice=winner_inv,
                    actor_id=safe_auth.user.id,
                    actor_role_snapshot=_role_snapshot(safe_auth),
                    file_sha256=file_sha,
                    original_filename=safe_name,
                )
                tx_db.commit()
                return (
                    "done",
                    (
                        InvoiceUploadResponse(
                            invoice_id=winner_inv.id,
                            deduplicated=True,
                            status=winner_inv.status,
                            is_preliminary=bool(winner_inv.is_preliminary),
                            file_sha256=file_sha,
                            extraction_attempt_no=_safe_extract_attempt_no(tx_db, winner_inv),
                            matching_run_version=_safe_matching_run_version(tx_db, winner_inv),
                            findings_summary=FindingsSummaryDto(),
                            message=f"Exact SHA-256 duplicate of existing invoice #{winner_inv.id}.",
                        ),
                        False,
                    ),
                )
            _cleanup_unmanaged_new_file()
            raise exc
        except BaseException:
            tx_db.rollback()
            _cleanup_unmanaged_new_file()
            raise

        try:
            invoice = Invoice(
                document_id=doc_row.id,
                uploaded_by=safe_auth.user.id,
                status="Uploaded",
                is_preliminary=True,
            )
            tx_db.add(invoice)
            tx_db.flush()
            new_invoice_id = invoice.id

            append_audit_event(
                tx_db,
                action="INVOICE_UPLOADED",
                entity_type="invoice",
                entity_id=str(new_invoice_id),
                invoice_id=new_invoice_id,
                actor_id=safe_auth.user.id,
                actor_role_snapshot=_role_snapshot(safe_auth),
                after_json={
                    "file_sha256": file_sha,
                    "file_size_bytes": len(raw_bytes),
                    "page_count": pdf_val.page_count,
                },
            )
            validate_transition(invoice.status, "Extracting")
            invoice.status = "Extracting"
            tx_db.commit()
            return ("proceed", new_invoice_id)
        except BaseException:
            tx_db.rollback()
            _cleanup_unmanaged_new_file()
            raise

    tx1_kind, tx1_data = run_with_deadlock_retry(
        db,
        _tx_upload_or_dedupe,
        session_factory=session_factory,
        operation_name="upload_register_document",
    )
    if tx1_kind == "reprocess_failed":
        reproc = reprocess_invoice(
            db,
            auth_ctx=safe_auth,
            settings=settings,
            invoice_id=int(tx1_data),
            mode="extraction",
            reason="Re-uploaded identical PDF after prior Extraction Failed attempt.",
            extractor=extractor,
            session_factory=session_factory,
        )
        return (
            InvoiceUploadResponse(
                invoice_id=reproc.invoice_id,
                deduplicated=False,
                status=reproc.status,
                is_preliminary=reproc.is_preliminary,
                file_sha256=file_sha,
                extraction_attempt_no=reproc.extraction_attempt_no,
                matching_run_version=reproc.matching_run_version,
                findings_summary=reproc.findings_summary,
                message=reproc.message,
            ),
            False,
        )
    if tx1_kind == "done":
        return tx1_data

    invoice_id = int(tx1_data)

    # Run Stage 4 extraction & grounding once outside long MySQL row locks
    pipeline_res, match_input = run_extraction_pipeline(
        raw_bytes,
        filename=safe_name,
        content_type=normalized_mime,
        extractor=extractor,
        settings=settings,
        invoice_id=invoice_id,
    )

    def _tx_persist_initial_extraction_and_matching(tx_db: Session) -> tuple[InvoiceUploadResponse, bool]:
        locked_inv = lock_invoice(tx_db, invoice_id)
        assert locked_inv is not None
        has_match_handoff = bool(pipeline_res.extraction_succeeded and match_input is not None)
        attempt = persist_extraction_result(
            tx_db,
            invoice=locked_inv,
            result=pipeline_res,
            actor_id=safe_auth.user.id,
            actor_role_snapshot=_role_snapshot(safe_auth),
            update_invoice_status=not has_match_handoff,
            defer_invoice_number_mutation=has_match_handoff,
        )

        if not pipeline_res.extraction_succeeded or match_input is None:
            tx_db.commit()
            return (
                InvoiceUploadResponse(
                    invoice_id=locked_inv.id,
                    deduplicated=False,
                    status=locked_inv.status,
                    is_preliminary=bool(locked_inv.is_preliminary),
                    file_sha256=file_sha,
                    extraction_attempt_no=attempt.attempt_no,
                    matching_run_version=None,
                    findings_summary=FindingsSummaryDto(),
                    message=pipeline_res.error_message or "Extraction failed.",
                ),
                True,
            )

        run, _eval_result = _execute_matching_and_persist(
            tx_db,
            invoice=locked_inv,
            match_input=match_input,
            trigger_type="Initial",
            actor_id=safe_auth.user.id,
            actor_role_snapshot=_role_snapshot(safe_auth),
            settings=settings,
        )
        tx_db.commit()

        tx_db.refresh(run)
        return (
            InvoiceUploadResponse(
                invoice_id=locked_inv.id,
                deduplicated=False,
                status=locked_inv.status,
                is_preliminary=bool(locked_inv.is_preliminary),
                file_sha256=file_sha,
                extraction_attempt_no=attempt.attempt_no,
                matching_run_version=run.version_no,
                findings_summary=_load_findings_summary_for_invoice(tx_db, locked_inv),
                message=f"Invoice processed with status '{locked_inv.status}'.",
            ),
            True,
        )

    return run_with_deadlock_retry(
        db,
        _tx_persist_initial_extraction_and_matching,
        session_factory=session_factory,
        operation_name="upload_persist_extraction_and_matching",
    )


def reprocess_invoice(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
    mode: str = "auto",
    reason: Optional[str] = None,
    extractor: Optional[BaseExtractor] = None,
    session_factory: Optional[sessionmaker[Session]] = None,
) -> ReprocessResponse:
    """Re-run extraction or deterministic matching with bounded Error 1213 deadlock retry."""
    safe_auth = _snapshot_auth_context(auth_ctx)

    def _tx_reprocess_stage1(tx_db: Session) -> tuple[str, Any]:
        locked_inv = lock_invoice(tx_db, invoice_id)
        if locked_inv is None:
            raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")

        _authorize_reprocess(safe_auth, locked_inv)

        effective_mode = "extraction" if locked_inv.status == "Extraction Failed" else ("matching" if mode == "auto" else mode)

        if effective_mode == "matching":
            if locked_inv.current_extraction_attempt_id is None:
                raise WorkflowError(
                    409,
                    "INVALID_STATE_TRANSITION",
                    "Cannot run matching before a successful extraction exists.",
                )
            prior_attempt = tx_db.get(ExtractionAttempt, locked_inv.current_extraction_attempt_id)
            if prior_attempt is None or prior_attempt.status != "Succeeded":
                raise WorkflowError(
                    409,
                    "INVALID_STATE_TRANSITION",
                    "Cannot run matching without a succeeded extraction attempt.",
                )

            evidence_rows = get_evidence_for_attempt(
                tx_db, invoice_id=locked_inv.id, extraction_attempt_id=prior_attempt.id
            )
            match_input = _build_match_input_from_db(
                tx_db, invoice=locked_inv, evidence_rows=evidence_rows, lines=locked_inv.lines
            )
            run, _eval_res = _execute_matching_and_persist(
                tx_db,
                invoice=locked_inv,
                match_input=match_input,
                trigger_type="Reprocess",
                actor_id=safe_auth.user.id,
                actor_role_snapshot=_role_snapshot(safe_auth),
                settings=settings,
            )
            append_audit_event(
                tx_db,
                action="INVOICE_REPROCESSED",
                entity_type="invoice",
                entity_id=str(locked_inv.id),
                invoice_id=locked_inv.id,
                actor_id=safe_auth.user.id,
                actor_role_snapshot=_role_snapshot(safe_auth),
                reason=reason or "Re-evaluated deterministic three-way matching rules.",
                after_json={"mode": "matching", "matching_run_version": run.version_no, "status": locked_inv.status},
            )
            tx_db.commit()
            return (
                "done",
                ReprocessResponse(
                    invoice_id=locked_inv.id,
                    mode_executed="matching",
                    status=locked_inv.status,
                    is_preliminary=bool(locked_inv.is_preliminary),
                    preserved_prior_extraction=True,
                    extraction_attempt_no=prior_attempt.attempt_no,
                    matching_run_version=run.version_no,
                    findings_summary=_load_findings_summary_for_invoice(tx_db, locked_inv),
                    message=f"Matching re-run completed cleanly (v{run.version_no}).",
                ),
            )

        # Extraction reprocess mode: read stored PDF, then release row lock before slow PDF/LLM work
        doc = locked_inv.document
        if doc is None:
            raise WorkflowError(404, "NOT_FOUND", "Uploaded PDF document metadata missing for invoice.")
        raw_bytes = read_stored_pdf_bytes(settings, doc.storage_path)
        original_filename = doc.original_filename
        mime_type = doc.mime_type
        tx_db.rollback()
        return ("extract", (raw_bytes, original_filename, mime_type))

    stage1_kind, stage1_data = run_with_deadlock_retry(
        db,
        _tx_reprocess_stage1,
        session_factory=session_factory,
        operation_name="reprocess_prepare_or_matching",
    )
    if stage1_kind == "done":
        return stage1_data

    raw_bytes, original_filename, mime_type = stage1_data

    # Run Stage 4 extraction & grounding once outside MySQL locks
    pipeline_res, match_input = run_extraction_pipeline(
        raw_bytes,
        filename=original_filename,
        content_type=mime_type,
        extractor=extractor,
        settings=settings,
        invoice_id=invoice_id,
    )

    def _tx_reprocess_stage2(tx_db: Session) -> ReprocessResponse:
        locked_inv = lock_invoice(tx_db, invoice_id)
        if locked_inv is None:
            raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
        # Revalidate latest committed status and caller role under lock (prevents stale Uploader overwrite races)
        _authorize_reprocess(safe_auth, locked_inv)

        prior_succeeded_id = next(
            (
                a.id
                for a in sorted(locked_inv.extraction_attempts, key=lambda x: x.attempt_no, reverse=True)
                if a.status == "Succeeded"
            ),
            None,
        )
        has_match_handoff = bool(pipeline_res.extraction_succeeded and match_input is not None)
        attempt = persist_extraction_result(
            tx_db,
            invoice=locked_inv,
            result=pipeline_res,
            actor_id=safe_auth.user.id,
            actor_role_snapshot=_role_snapshot(safe_auth),
            update_invoice_status=not has_match_handoff,
            defer_invoice_number_mutation=has_match_handoff,
        )

        if not pipeline_res.extraction_succeeded or match_input is None:
            tx_db.commit()
            preserved = prior_succeeded_id is not None
            return ReprocessResponse(
                invoice_id=locked_inv.id,
                mode_executed="extraction",
                status=locked_inv.status,
                is_preliminary=bool(locked_inv.is_preliminary),
                preserved_prior_extraction=preserved,
                extraction_attempt_no=attempt.attempt_no,
                matching_run_version=_safe_matching_run_version(tx_db, locked_inv),
                findings_summary=_load_findings_summary_for_invoice(tx_db, locked_inv),
                message=(
                    "Re-extraction failed; preserved prior successful extraction data."
                    if preserved
                    else (pipeline_res.error_message or "Re-extraction failed.")
                ),
            )

        run, _eval_res = _execute_matching_and_persist(
            tx_db,
            invoice=locked_inv,
            match_input=match_input,
            trigger_type="Reprocess",
            actor_id=safe_auth.user.id,
            actor_role_snapshot=_role_snapshot(safe_auth),
            settings=settings,
        )
        append_audit_event(
            tx_db,
            action="INVOICE_REPROCESSED",
            entity_type="invoice",
            entity_id=str(locked_inv.id),
            invoice_id=locked_inv.id,
            actor_id=safe_auth.user.id,
            actor_role_snapshot=_role_snapshot(safe_auth),
            reason=reason or "Reprocessed PDF extraction and deterministic matching.",
            after_json={
                "mode": "extraction",
                "extraction_attempt_no": attempt.attempt_no,
                "matching_run_version": run.version_no,
                "status": locked_inv.status,
            },
        )
        tx_db.commit()
        return ReprocessResponse(
            invoice_id=locked_inv.id,
            mode_executed="extraction",
            status=locked_inv.status,
            is_preliminary=bool(locked_inv.is_preliminary),
            preserved_prior_extraction=False,
            extraction_attempt_no=attempt.attempt_no,
            matching_run_version=run.version_no,
            findings_summary=_load_findings_summary_for_invoice(tx_db, locked_inv),
            message=f"Extraction and matching reprocessed cleanly (attempt {attempt.attempt_no}, run v{run.version_no}).",
        )

    return run_with_deadlock_retry(
        db,
        _tx_reprocess_stage2,
        session_factory=session_factory,
        operation_name="reprocess_persist_extraction_and_matching",
    )


def apply_field_corrections(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
    payload: ApplyCorrectionsRequest,
    session_factory: Optional[sessionmaker[Session]] = None,
) -> CorrectionResponse:
    """Apply validated Reviewer corrections atomically with bounded Error 1213 retry."""
    _require_service_role(auth_ctx, "Reviewer")
    safe_auth = _snapshot_auth_context(auth_ctx)
    return run_with_deadlock_retry(
        db,
        lambda tx_db: _apply_field_corrections_once(
            tx_db,
            auth_ctx=safe_auth,
            settings=settings,
            invoice_id=invoice_id,
            payload=payload,
        ),
        session_factory=session_factory,
        operation_name="apply_field_corrections",
    )


def _apply_field_corrections_once(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
    payload: ApplyCorrectionsRequest,
) -> CorrectionResponse:
    """Execute one transactional attempt of Reviewer field corrections."""
    _require_service_role(auth_ctx, "Reviewer")
    locked_inv = lock_invoice(db, invoice_id)
    if locked_inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")

    ensure_not_self_approval(uploaded_by=locked_inv.uploaded_by, actor_user_id=auth_ctx.user.id)
    ensure_not_terminal(locked_inv.status, action="correct fields on")

    if locked_inv.status not in {"Needs Review", "Flagged", "Matched"}:
        raise WorkflowError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Cannot correct fields while invoice status is '{locked_inv.status}'.",
            details={"current_status": locked_inv.status},
        )

    prior_attempt_id = locked_inv.current_extraction_attempt_id
    prior_attempt = db.get(ExtractionAttempt, prior_attempt_id) if prior_attempt_id else None
    if prior_attempt is None or prior_attempt.status != "Succeeded":
        raise WorkflowError(
            409,
            "INVALID_STATE_TRANSITION",
            "Cannot apply field corrections without an existing succeeded extraction attempt.",
        )

    active_lines = sorted(
        (ln for ln in locked_inv.lines if ln.is_active),
        key=lambda x: x.line_no,
    )
    active_line_map: dict[int, InvoiceLine] = {ln.line_no: ln for ln in active_lines}
    prior_evidence = get_evidence_for_attempt(
        db, invoice_id=locked_inv.id, extraction_attempt_id=prior_attempt.id
    )
    evidence_by_path: dict[str, ExtractionFieldEvidence] = {ev.field_path: ev for ev in prior_evidence}

    # Build mutable line clones upfront (preserving old rows untouched)
    cloned_lines_by_no: dict[int, dict[str, Any]] = {
        ln.line_no: {
            "line_no": ln.line_no,
            "line_type": ln.line_type,
            "item_code": ln.item_code,
            "item_name": ln.item_name,
            "hsn_code": ln.hsn_code,
            "qty": ln.qty,
            "unit_price": ln.unit_price,
            "gst_rate": ln.gst_rate,
            "taxable_amount": ln.taxable_amount,
            "tax_amount": ln.tax_amount,
            "line_total": ln.line_total,
            "matched_po_line_id": ln.matched_po_line_id,
            "match_confidence": ln.match_confidence,
            "is_human_corrected": False,
        }
        for ln in active_lines
    }

    parsed_updates: list[tuple[str, Optional[str], Optional[str], str]] = []
    deferred_po_bindings: list[tuple[int, Optional[str], str]] = []
    header_po_changed = False
    identity_edited_lines: set[int] = set()
    pending_invoice_number_raw: Optional[str] = None

    # Pass 1: validate header edits and non-PO-binding line edits first so Pass 2 validates
    # matched_po_line_id against the updated PO reference, SKU, HSN, and description.
    for item in payload.corrections:
        fpath = item.field_path.strip()
        raw_new = item.new_value.strip() if item.new_value is not None else None

        if fpath in SUPPORTED_HEADER_CORRECTION_FIELDS:
            prev_val = (
                pending_invoice_number_raw
                if (fpath == "header.invoice_number" and pending_invoice_number_raw is not None)
                else _read_current_header_str(locked_inv, evidence_by_path, fpath)
            )
            formatted_val = _validate_and_apply_header_correction(
                locked_inv,
                evidence_by_path,
                fpath,
                raw_new,
                defer_invoice_number_mutation=True,
            )
            if fpath == "header.invoice_number":
                pending_invoice_number_raw = formatted_val
            if fpath == "header.po_reference":
                header_po_changed = True
            parsed_updates.append((fpath, prev_val, formatted_val, item.reason))
            continue

        line_match = LINE_PATH_RE.match(fpath)
        if line_match:
            line_no = int(line_match.group(1))
            attr = line_match.group(2)
            if attr not in SUPPORTED_LINE_CORRECTION_FIELDS:
                raise WorkflowError(
                    422,
                    "VALIDATION_ERROR",
                    f"Unsupported line correction attribute '{attr}'.",
                    details={"field_path": fpath},
                )
            if line_no not in cloned_lines_by_no:
                raise WorkflowError(
                    422,
                    "VALIDATION_ERROR",
                    f"Invoice line {line_no} does not exist among active lines.",
                    details={"field_path": fpath},
                )
            target_line = cloned_lines_by_no[line_no]
            canonical_attr = "description" if attr == "item_name" else attr
            if canonical_attr == "matched_po_line_id":
                deferred_po_bindings.append((line_no, raw_new, item.reason))
                continue
            if canonical_attr in {"item_code", "hsn_code", "description", "line_type"}:
                identity_edited_lines.add(line_no)
            canonical_path = f"lines[{line_no}].{canonical_attr}"
            prev_val = _read_current_line_str(target_line, canonical_attr)
            formatted_val = _validate_and_apply_line_correction(
                db,
                invoice=locked_inv,
                line_dict=target_line,
                attr=canonical_attr,
                raw_new=raw_new,
            )
            target_line["is_human_corrected"] = True
            parsed_updates.append((canonical_path, prev_val, formatted_val, item.reason))
            continue

        raise WorkflowError(
            422,
            "VALIDATION_ERROR",
            f"Unsupported or invalid correction field_path '{fpath}'.",
            details={"field_path": fpath},
        )

    # Pass 2: validate explicit PO-line confirmations against SKU/HSN/description/PO rules
    explicit_po_bound_lines: set[int] = set()
    for line_no, raw_new, reason_text in deferred_po_bindings:
        target_line = cloned_lines_by_no[line_no]
        canonical_path = f"lines[{line_no}].matched_po_line_id"
        prev_val = _read_current_line_str(target_line, "matched_po_line_id")
        formatted_val = _validate_and_apply_line_correction(
            db,
            invoice=locked_inv,
            line_dict=target_line,
            attr="matched_po_line_id",
            raw_new=raw_new,
        )
        target_line["is_human_corrected"] = True
        explicit_po_bound_lines.add(line_no)
        parsed_updates.append((canonical_path, prev_val, formatted_val, reason_text))

    # Invalidate any prior HumanConfirmed PO-line binding if PO/SKU/HSN/description changed incompatibly
    invalidated_confirm_paths: set[str] = set()
    if header_po_changed or identity_edited_lines:
        po_now, _dns_now = load_po_and_grn_snapshots(db, locked_inv.po_ref_raw)
        po_lines_map = {pl.id: pl for pl in po_now.lines} if po_now is not None else {}
        for line_no, target_line in cloned_lines_by_no.items():
            if line_no in explicit_po_bound_lines:
                continue
            confirm_path = f"lines[{line_no}].matched_po_line_id"
            prior_ev = evidence_by_path.get(confirm_path)
            if prior_ev is None or prior_ev.grounding_status != "HumanConfirmed":
                continue
            if not header_po_changed and line_no not in identity_edited_lines:
                continue
            bound_id = target_line.get("matched_po_line_id")
            pl = po_lines_map.get(bound_id) if bound_id is not None else None
            if pl is None or not _is_line_compatible_with_po_line(target_line, pl):
                target_line["matched_po_line_id"] = None
                target_line["match_confidence"] = None
                invalidated_confirm_paths.add(confirm_path)

    # Create new versioned ExtractionAttempt for this human correction batch
    locked_attempts = get_extraction_attempts_for_invoice(db, locked_inv.id)
    next_attempt_no = (max((a.attempt_no for a in locked_attempts), default=0)) + 1

    corr_attempt = ExtractionAttempt(
        invoice_id=locked_inv.id,
        attempt_no=next_attempt_no,
        provider="human_correction",
        model_name="reviewer-correction",
        prompt_version=PROMPT_VERSION,
        status="Succeeded",
        retry_count=0,
    )
    db.add(corr_attempt)
    db.flush()

    now = utc_now()
    for fpath, prev_val, new_val, reason_text in parsed_updates:
        db.add(
            FieldCorrection(
                invoice_id=locked_inv.id,
                field_path=fpath[:120],
                previous_value=prev_val,
                new_value=new_val,
                previous_attempt_id=prior_attempt.id,
                corrected_by=auth_ctx.user.id,
                reason=reason_text,
            )
        )

    updated_paths = {u[0]: (u[1], u[2]) for u in parsed_updates}
    new_evidence_rows: list[ExtractionFieldEvidence] = []

    for old_ev in prior_evidence:
        if old_ev.field_path in invalidated_confirm_paths:
            new_ev = ExtractionFieldEvidence(
                extraction_attempt_id=corr_attempt.id,
                invoice_id=locked_inv.id,
                field_path=old_ev.field_path,
                extracted_value=None,
                page_number=old_ev.page_number,
                supporting_quote=old_ev.supporting_quote,
                grounding_status="Missing",
                label_proximity_passed=None,
                confidence_score=None,
                is_human_corrected=True,
                corrected_from_value=old_ev.extracted_value,
                verified_by=auth_ctx.user.id,
                verified_at=now,
            )
        elif old_ev.field_path in updated_paths:
            prev_v, new_v = updated_paths[old_ev.field_path]
            cleared_binding = old_ev.field_path.endswith(".matched_po_line_id") and new_v is None
            new_ev = ExtractionFieldEvidence(
                extraction_attempt_id=corr_attempt.id,
                invoice_id=locked_inv.id,
                field_path=old_ev.field_path,
                extracted_value=new_v,
                page_number=old_ev.page_number,
                supporting_quote=old_ev.supporting_quote,
                grounding_status="Missing" if cleared_binding else "HumanConfirmed",
                label_proximity_passed=None if cleared_binding else True,
                confidence_score=None if cleared_binding else Decimal("1.0000"),
                is_human_corrected=True,
                corrected_from_value=prev_v,
                verified_by=auth_ctx.user.id,
                verified_at=now,
            )
        else:
            new_ev = ExtractionFieldEvidence(
                extraction_attempt_id=corr_attempt.id,
                invoice_id=locked_inv.id,
                field_path=old_ev.field_path,
                extracted_value=old_ev.extracted_value,
                page_number=old_ev.page_number,
                supporting_quote=old_ev.supporting_quote,
                grounding_status=old_ev.grounding_status,
                label_proximity_passed=old_ev.label_proximity_passed,
                confidence_score=old_ev.confidence_score,
                is_human_corrected=old_ev.is_human_corrected,
                corrected_from_value=old_ev.corrected_from_value,
                verified_by=old_ev.verified_by,
                verified_at=old_ev.verified_at,
            )
        db.add(new_ev)
        new_evidence_rows.append(new_ev)

    seen_ev_paths = {ev.field_path for ev in new_evidence_rows}
    for fpath, prev_v, new_v, _r in parsed_updates:
        if fpath not in seen_ev_paths:
            cleared_binding = fpath.endswith(".matched_po_line_id") and new_v is None
            new_ev = ExtractionFieldEvidence(
                extraction_attempt_id=corr_attempt.id,
                invoice_id=locked_inv.id,
                field_path=fpath[:120],
                extracted_value=new_v,
                page_number=None,
                supporting_quote=None,
                grounding_status="Missing" if cleared_binding else "HumanConfirmed",
                label_proximity_passed=None if cleared_binding else True,
                confidence_score=None if cleared_binding else Decimal("1.0000"),
                is_human_corrected=True,
                corrected_from_value=prev_v,
                verified_by=auth_ctx.user.id,
                verified_at=now,
            )
            db.add(new_ev)
            new_evidence_rows.append(new_ev)
            seen_ev_paths.add(fpath)

    # Version invoice_lines cleanly (archive previous lines as is_active=False)
    next_line_ver = max((ln.version_no for ln in locked_inv.lines), default=0) + 1
    for old_ln in active_lines:
        old_ln.is_active = False

    new_lines: list[InvoiceLine] = []
    for line_no in sorted(cloned_lines_by_no):
        data = cloned_lines_by_no[line_no]
        nl = InvoiceLine(
            invoice_id=locked_inv.id,
            extraction_attempt_id=corr_attempt.id,
            version_no=next_line_ver,
            line_no=data["line_no"],
            line_type=data["line_type"],
            item_code=data["item_code"],
            item_name=data["item_name"],
            hsn_code=data["hsn_code"],
            qty=data["qty"],
            unit_price=data["unit_price"],
            gst_rate=data["gst_rate"],
            taxable_amount=data["taxable_amount"],
            tax_amount=data["tax_amount"],
            line_total=data["line_total"],
            matched_po_line_id=data["matched_po_line_id"],
            match_confidence=data["match_confidence"],
            is_human_corrected=data["is_human_corrected"],
            is_active=True,
        )
        db.add(nl)
        new_lines.append(nl)

    locked_inv.current_extraction_attempt_id = corr_attempt.id
    # Recompute preliminary status from updated FieldEvidence:
    # Any remaining Failed critical field or Missing mandatory critical field keeps is_preliminary=True.
    has_ungrounded = _has_remaining_ungrounded_evidence(new_evidence_rows)
    locked_inv.is_preliminary = has_ungrounded
    db.flush()

    match_input = _build_match_input_from_db(
        db,
        invoice=locked_inv,
        evidence_rows=new_evidence_rows,
        lines=new_lines,
        pending_invoice_number_raw=pending_invoice_number_raw,
    )
    run, _eval_res = _execute_matching_and_persist(
        db,
        invoice=locked_inv,
        match_input=match_input,
        trigger_type="HumanCorrection",
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=_role_snapshot(auth_ctx),
        settings=settings,
    )

    append_audit_event(
        db,
        action="FIELD_CORRECTED",
        entity_type="invoice",
        entity_id=str(locked_inv.id),
        invoice_id=locked_inv.id,
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=_role_snapshot(auth_ctx),
        reason="; ".join(u[3] for u in parsed_updates),
        after_json={
            "extraction_attempt_no": corr_attempt.attempt_no,
            "line_version_no": next_line_ver,
            "matching_run_version": run.version_no,
            "corrected_fields": [u[0] for u in parsed_updates],
            "status": locked_inv.status,
            "is_preliminary": locked_inv.is_preliminary,
        },
    )
    db.commit()

    return CorrectionResponse(
        invoice_id=locked_inv.id,
        status=locked_inv.status,
        is_preliminary=bool(locked_inv.is_preliminary),
        new_extraction_attempt_no=corr_attempt.attempt_no,
        new_line_version_no=next_line_ver,
        matching_run_version=run.version_no,
        corrections_applied=len(parsed_updates),
        findings_summary=_load_findings_summary_for_invoice(db, locked_inv),
    )


def _has_remaining_ungrounded_evidence(evidence_rows: list[ExtractionFieldEvidence]) -> bool:
    ev_by_path = {ev.field_path: ev for ev in evidence_rows}
    for req_path in CRITICAL_HEADER_PATHS:
        ev = ev_by_path.get(req_path)
        if ev is None or ev.grounding_status not in {"Verified", "HumanConfirmed"}:
            return True
    for ev in evidence_rows:
        if ev.grounding_status == "Failed":
            return True
        if (
            ev.field_path.startswith("lines[")
            and ev.field_path.endswith((".description", ".qty", ".unit_price", ".gst_rate", ".line_total"))
            and ev.grounding_status == "Missing"
        ):
            # Ignore qty/unit_price/gst_rate if HumanConfirmed line exists; check only failed or missing criticals
            if ev.extracted_value:
                return True
        if ev.field_path.startswith("lines[") and ev.field_path.endswith(".discount_amount") and ev.extracted_value:
            try:
                disc_dec = parse_decimal(ev.extracted_value, field_name=ev.field_path, allow_negative=False)
                if disc_dec > Decimal("0.00"):
                    return True
            except FinancialValueError:
                return True
    return False


def _read_current_header_str(
    invoice: Invoice,
    evidence_by_path: dict[str, ExtractionFieldEvidence],
    fpath: str,
) -> Optional[str]:
    if fpath == "header.supplier_name":
        ev = evidence_by_path.get(fpath)
        return ev.extracted_value if ev else None
    if fpath == "header.supplier_gstin":
        return invoice.supplier_gstin_raw
    if fpath == "header.buyer_gstin":
        return invoice.buyer_gstin_raw
    if fpath == "header.invoice_number":
        return invoice.invoice_number_raw
    if fpath == "header.invoice_date":
        return invoice.invoice_date.isoformat() if invoice.invoice_date else None
    if fpath == "header.supply_date":
        ev = evidence_by_path.get(fpath)
        return ev.extracted_value if ev else None
    if fpath == "header.po_reference":
        return invoice.po_ref_raw
    if fpath == "header.place_of_supply":
        return invoice.place_of_supply
    if fpath == "header.tax_type":
        return invoice.tax_type
    if fpath == "header.taxable_value":
        return f"{invoice.taxable_value:.2f}" if invoice.taxable_value is not None else None
    if fpath == "header.cgst_amount":
        return f"{invoice.cgst_amount:.2f}" if invoice.cgst_amount is not None else None
    if fpath == "header.sgst_amount":
        return f"{invoice.sgst_amount:.2f}" if invoice.sgst_amount is not None else None
    if fpath == "header.igst_amount":
        return f"{invoice.igst_amount:.2f}" if invoice.igst_amount is not None else None
    if fpath == "header.round_off_amount":
        return f"{invoice.round_off_amount:.2f}" if invoice.round_off_amount is not None else None
    if fpath == "header.grand_total":
        return f"{invoice.grand_total:.2f}" if invoice.grand_total is not None else None
    return None


def _validate_and_apply_header_correction(
    invoice: Invoice,
    evidence_by_path: dict[str, ExtractionFieldEvidence],
    fpath: str,
    raw_new: Optional[str],
    *,
    defer_invoice_number_mutation: bool = False,
) -> Optional[str]:
    if fpath in {"header.supplier_name", "header.po_reference", "header.place_of_supply"}:
        if not raw_new:
            raise WorkflowError(422, "VALIDATION_ERROR", f"{fpath} cannot be empty.")
        if fpath == "header.po_reference":
            invoice.po_ref_raw = raw_new[:80]
            return invoice.po_ref_raw
        if fpath == "header.place_of_supply":
            invoice.place_of_supply = raw_new[:100]
            return invoice.place_of_supply
        return raw_new[:200]

    if fpath in {"header.supplier_gstin", "header.buyer_gstin"}:
        if not raw_new:
            raise WorkflowError(422, "VALIDATION_ERROR", f"{fpath} cannot be empty.")
        cleaned = re.sub(r"\s+", "", raw_new.upper())
        if not GSTIN_FORMAT_RE.match(cleaned):
            raise WorkflowError(422, "VALIDATION_ERROR", f"Invalid GSTIN format for {fpath}: {cleaned!r}.")
        if fpath == "header.supplier_gstin":
            invoice.supplier_gstin_raw = cleaned
        else:
            invoice.buyer_gstin_raw = cleaned
        return cleaned

    if fpath == "header.invoice_number":
        if not raw_new:
            raise WorkflowError(422, "VALIDATION_ERROR", "header.invoice_number cannot be empty.")
        try:
            norm = normalize_invoice_number(raw_new)
        except ValueError as exc:
            raise WorkflowError(422, "VALIDATION_ERROR", str(exc)) from exc
        formatted_inv_num = raw_new[:80]
        if not defer_invoice_number_mutation:
            invoice.invoice_number_raw = formatted_inv_num
            invoice.normalized_invoice_number = norm[:80]
        return formatted_inv_num

    if fpath in {"header.invoice_date", "header.supply_date"}:
        if not raw_new:
            raise WorkflowError(422, "VALIDATION_ERROR", f"{fpath} cannot be empty.")
        parsed_dt, err = parse_flexible_date(raw_new)
        if err or parsed_dt is None:
            raise WorkflowError(422, "VALIDATION_ERROR", err or f"Invalid date for {fpath}.")
        if fpath == "header.invoice_date":
            invoice.invoice_date = parsed_dt
        return parsed_dt.isoformat()

    if fpath == "header.tax_type":
        if raw_new not in {"CGST+SGST", "IGST", "MIXED", "UNKNOWN"}:
            raise WorkflowError(422, "VALIDATION_ERROR", f"Invalid tax_type {raw_new!r}.")
        invoice.tax_type = raw_new
        return raw_new

    # Monetary fields
    if raw_new is None or not raw_new:
        raise WorkflowError(422, "VALIDATION_ERROR", f"{fpath} requires a valid decimal amount.")
    allow_neg = fpath == "header.round_off_amount"
    try:
        dec = parse_decimal(raw_new, field_name=fpath, allow_negative=allow_neg)
        q_val = quantize_currency(dec, field_name=fpath, allow_negative=allow_neg)
    except FinancialValueError as exc:
        raise WorkflowError(422, "VALIDATION_ERROR", str(exc)) from exc

    attr = fpath.split(".", 1)[1]
    setattr(invoice, attr, q_val)
    return f"{q_val:.2f}"


def _read_current_line_str(line_dict: dict[str, Any], attr: str) -> Optional[str]:
    val = line_dict.get("item_name" if attr == "description" else attr)
    if val is None:
        return None
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _check_po_line_compatibility(line_dict: dict[str, Any], po_line: Any) -> Optional[str]:
    if line_dict.get("line_type") != "ITEM":
        return "Only ITEM lines can be confirmed to a PO line."
    inv_code = normalize_item_code(line_dict.get("item_code"))
    po_code = normalize_item_code(po_line.item_code)
    if inv_code and po_code and inv_code != po_code:
        return (
            f"Explicit SKU conflict: invoice item_code '{line_dict.get('item_code')}' "
            f"differs from PO SKU '{po_line.item_code}'."
        )
    inv_hsn = (line_dict.get("hsn_code") or "").strip()
    if inv_hsn and inv_hsn != po_line.hsn_code.strip():
        return (
            f"HSN mismatch: invoice HSN '{inv_hsn}' differs from PO HSN '{po_line.hsn_code}'."
        )
    name_sim = compute_name_similarity_score(line_dict.get("item_name") or "", po_line.item_name)
    if name_sim < 60:
        return (
            f"Material description mismatch (similarity {name_sim}% < 60%) "
            f"against PO item '{po_line.item_name}'."
        )
    return None


def _is_line_compatible_with_po_line(line_dict: dict[str, Any], po_line: Any) -> bool:
    return _check_po_line_compatibility(line_dict, po_line) is None


def _validate_and_apply_line_correction(
    db: Session,
    *,
    invoice: Invoice,
    line_dict: dict[str, Any],
    attr: str,
    raw_new: Optional[str],
) -> Optional[str]:
    if attr == "line_type":
        if raw_new not in {"ITEM", "ROUND_OFF", "ADDITIONAL_CHARGE"}:
            raise WorkflowError(422, "VALIDATION_ERROR", f"Invalid line_type {raw_new!r}.")
        line_dict["line_type"] = raw_new
        return raw_new

    if attr == "description":
        if not raw_new:
            raise WorkflowError(422, "VALIDATION_ERROR", "Line description cannot be empty.")
        line_dict["item_name"] = raw_new[:255]
        return line_dict["item_name"]

    if attr == "item_code":
        val = raw_new[:60] if raw_new else None
        line_dict["item_code"] = val
        return val

    if attr == "hsn_code":
        val = re.sub(r"\s+", "", raw_new)[:8] if raw_new else None
        line_dict["hsn_code"] = val
        return val

    if attr == "is_explicit_round_off_label":
        if raw_new not in {"true", "false"}:
            raise WorkflowError(422, "VALIDATION_ERROR", "is_explicit_round_off_label must be 'true' or 'false'.")
        return raw_new

    if attr == "matched_po_line_id":
        if not raw_new:
            line_dict["matched_po_line_id"] = None
            line_dict["match_confidence"] = None
            return None
        if not raw_new.isdigit() or int(raw_new) <= 0:
            raise WorkflowError(422, "VALIDATION_ERROR", "matched_po_line_id must be a positive integer.")
        po_line_id = int(raw_new)
        po, _dns = load_po_and_grn_snapshots(db, invoice.po_ref_raw)
        po_line = next((pl for pl in po.lines if pl.id == po_line_id), None) if po is not None else None
        if po is None or po_line is None:
            raise WorkflowError(
                422,
                "VALIDATION_ERROR",
                f"PO line #{po_line_id} does not belong to invoice PO '{invoice.po_ref_raw or ''}'.",
            )
        compat_err = _check_po_line_compatibility(line_dict, po_line)
        if compat_err is not None:
            raise WorkflowError(
                422,
                "VALIDATION_ERROR",
                compat_err,
                details={"matched_po_line_id": po_line_id, "po_line_id": po_line.id},
            )
        line_dict["matched_po_line_id"] = po_line_id
        line_dict["match_confidence"] = Decimal("100.00")
        return str(po_line_id)

    if not raw_new:
        raise WorkflowError(422, "VALIDATION_ERROR", f"Line attribute '{attr}' requires a numeric value.")

    is_ro = line_dict["line_type"] == "ROUND_OFF"
    try:
        if attr == "qty":
            dec = parse_decimal(raw_new, field_name="qty", allow_negative=False, allow_zero=False)
            q_val = quantize_qty_or_price(dec, field_name="qty", max_value=MAX_QUANTITY, allow_zero=False)
            line_dict["qty"] = q_val
            return f"{q_val:.4f}"
        if attr == "unit_price":
            dec = parse_decimal(raw_new, field_name="unit_price", allow_negative=is_ro, allow_zero=True)
            q_val = quantize_qty_or_price(
                dec, field_name="unit_price", max_value=MAX_UNIT_PRICE, allow_negative=is_ro, allow_zero=True
            )
            line_dict["unit_price"] = q_val
            return f"{q_val:.4f}"
        if attr == "gst_rate":
            dec = parse_decimal(
                raw_new,
                field_name="gst_rate",
                allow_negative=False,
                min_value=MIN_GST_RATE,
                max_value=MAX_GST_RATE,
            )
            from decimal import ROUND_HALF_UP, localcontext

            with localcontext() as ctx:
                ctx.prec = 28
                q_val = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            line_dict["gst_rate"] = q_val
            return f"{q_val:.2f}"
        # taxable_amount, tax_amount, line_total
        allow_neg = is_ro and attr != "tax_amount"
        dec = parse_decimal(raw_new, field_name=attr, allow_negative=allow_neg)
        q_val = quantize_currency(dec, field_name=attr, allow_negative=allow_neg)
        line_dict[attr] = q_val
        return f"{q_val:.2f}"
    except FinancialValueError as exc:
        raise WorkflowError(422, "VALIDATION_ERROR", str(exc)) from exc


def override_price_variance_blocker(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
    matching_finding_id: int,
    reason: str,
    evidence_note: str,
    session_factory: Optional[sessionmaker[Session]] = None,
) -> OverrideResponse:
    """Override an eligible PRICE_VARIANCE Blocker with bounded Error 1213 deadlock retry."""
    _require_service_role(auth_ctx, "Reviewer")
    safe_auth = _snapshot_auth_context(auth_ctx)
    return run_with_deadlock_retry(
        db,
        lambda tx_db: _override_price_variance_blocker_once(
            tx_db,
            auth_ctx=safe_auth,
            invoice_id=invoice_id,
            matching_finding_id=matching_finding_id,
            reason=reason,
            evidence_note=evidence_note,
        ),
        session_factory=session_factory,
        operation_name="override_price_variance_blocker",
    )


def _override_price_variance_blocker_once(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
    matching_finding_id: int,
    reason: str,
    evidence_note: str,
) -> OverrideResponse:
    """Execute one transactional attempt of PRICE_VARIANCE blocker override."""
    _require_service_role(auth_ctx, "Reviewer")
    locked_inv = lock_invoice(db, invoice_id)
    if locked_inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")

    ensure_not_self_approval(uploaded_by=locked_inv.uploaded_by, actor_user_id=auth_ctx.user.id)
    ensure_not_terminal(locked_inv.status, action="override findings on")

    if locked_inv.current_matching_run_id is None:
        raise WorkflowError(409, "INVALID_STATE_TRANSITION", "Invoice has no active matching run.")

    finding = db.get(MatchingFinding, matching_finding_id)
    if (
        finding is None
        or finding.invoice_id != locked_inv.id
        or finding.matching_run_id != locked_inv.current_matching_run_id
    ):
        raise WorkflowError(
            404,
            "NOT_FOUND",
            f"Finding #{matching_finding_id} was not found on the current matching run for invoice #{invoice_id}.",
        )

    if finding.finding_code != "PRICE_VARIANCE" or not finding.is_overridable or finding.severity != "Blocker":
        raise WorkflowError(
            409,
            "NON_OVERRIDABLE_BLOCKER",
            f"Finding '{finding.finding_code}' is non-overridable; only eligible PRICE_VARIANCE findings may be overridden.",
            details={"finding_code": finding.finding_code, "severity": finding.severity},
        )

    existing_overrides = get_overrides_by_finding_ids(db, [finding.id])
    if finding.id in existing_overrides:
        raise WorkflowError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Finding #{finding.id} has already been overridden.",
        )

    override_row = BlockerOverride(
        invoice_id=locked_inv.id,
        matching_finding_id=finding.id,
        reviewer_id=auth_ctx.user.id,
        original_severity="Blocker",
        overridden_status="OVERRIDDEN",
        reason=reason,
        evidence_note=evidence_note,
    )
    db.add(override_row)
    db.flush()

    current_run = db.get(MatchingRun, locked_inv.current_matching_run_id)
    assert current_run is not None
    run_findings = list(current_run.findings)
    all_overrides = get_overrides_by_finding_ids(db, [f.id for f in run_findings])

    prev_status = locked_inv.status
    new_status = _compute_effective_status_from_run(
        is_preliminary=bool(locked_inv.is_preliminary),
        findings=run_findings,
        overrides_by_finding=all_overrides,
    )
    if new_status != prev_status:
        validate_transition(prev_status, new_status)
        locked_inv.status = new_status

    append_audit_event(
        db,
        action="BLOCKER_OVERRIDDEN",
        entity_type="blocker_override",
        entity_id=str(override_row.id),
        invoice_id=locked_inv.id,
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=_role_snapshot(auth_ctx),
        reason=reason,
        before_json={"invoice_status": prev_status, "finding_id": finding.id, "finding_code": finding.finding_code},
        after_json={
            "invoice_status": locked_inv.status,
            "finding_id": finding.id,
            "finding_code": finding.finding_code,
            "evidence_note": evidence_note,
        },
    )
    db.commit()

    return OverrideResponse(
        invoice_id=locked_inv.id,
        override=BlockerOverrideDto(
            id=override_row.id,
            matching_finding_id=override_row.matching_finding_id,
            reviewer_id=override_row.reviewer_id,
            original_severity=override_row.original_severity,
            overridden_status=override_row.overridden_status,
            reason=override_row.reason,
            evidence_note=override_row.evidence_note,
            evidence_document_path=override_row.evidence_document_path,
            created_at=override_row.created_at,
        ),
        status=locked_inv.status,
        is_preliminary=bool(locked_inv.is_preliminary),
        findings_summary=_summarize_findings(run_findings, all_overrides),
    )


def approve_invoice(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
    comment: Optional[str] = None,
    session_factory: Optional[sessionmaker[Session]] = None,
) -> DecisionResponse:
    """Approve whole invoice inside PO/Invoice lock with bounded Error 1213 deadlock retry."""
    _require_service_role(auth_ctx, "Reviewer")
    safe_auth = _snapshot_auth_context(auth_ctx)
    return run_with_deadlock_retry(
        db,
        lambda tx_db: _approve_invoice_once(
            tx_db,
            auth_ctx=safe_auth,
            settings=settings,
            invoice_id=invoice_id,
            comment=comment,
        ),
        session_factory=session_factory,
        operation_name="approve_invoice",
    )


def _approve_invoice_once(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
    comment: Optional[str] = None,
) -> DecisionResponse:
    """Execute one transactional attempt of whole-invoice approval."""
    _require_service_role(auth_ctx, "Reviewer")
    pre_inv = db.get(Invoice, invoice_id)
    if pre_inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")

    ensure_not_self_approval(uploaded_by=pre_inv.uploaded_by, actor_user_id=auth_ctx.user.id)

    # Hierarchical lock order: PurchaseOrder (if present) BEFORE Invoice -> prevents deadlocks
    locked_po_id = pre_inv.po_id
    if locked_po_id is not None:
        lock_purchase_order_for_approval(db, locked_po_id)

    locked_inv = lock_invoice(db, invoice_id)
    if locked_inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")

    if locked_inv.po_id != locked_po_id and locked_inv.po_id is not None:
        lock_purchase_order_for_approval(db, locked_inv.po_id)

    ensure_not_self_approval(uploaded_by=locked_inv.uploaded_by, actor_user_id=auth_ctx.user.id)
    ensure_not_terminal(locked_inv.status, action="approve")

    if locked_inv.status != "Matched":
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            f"Invoice status is '{locked_inv.status}'; only 'Matched' invoices can be approved.",
            details={"current_status": locked_inv.status},
        )
    if locked_inv.is_preliminary:
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            "Preliminary or ungrounded invoice cannot be approved.",
        )
    if locked_inv.po_id is None or locked_inv.vendor_id is None:
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            "Invoice must link to valid Vendor and Purchase Order before approval.",
        )
    if locked_inv.current_extraction_attempt_id is None or locked_inv.current_matching_run_id is None:
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            "Invoice requires complete extraction and matching records before approval.",
        )

    evidence_rows = get_evidence_for_attempt(
        db,
        invoice_id=locked_inv.id,
        extraction_attempt_id=locked_inv.current_extraction_attempt_id,
    )
    if _has_remaining_ungrounded_evidence(evidence_rows):
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            "One or more critical extracted fields lack Verified or HumanConfirmed grounding.",
        )

    current_run = db.get(MatchingRun, locked_inv.current_matching_run_id)
    assert current_run is not None
    run_findings = list(current_run.findings)
    overrides = get_overrides_by_finding_ids(db, [f.id for f in run_findings])

    if any(f.finding_code in NEEDS_REVIEW_FINDING_CODES or f.finding_code == "CONFIRMED_DUPLICATE" for f in run_findings):
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            "Invoice still has unresolved review or duplicate findings.",
        )

    overridden_pv_keys: set[tuple[Optional[int], Optional[str], Optional[str]]] = set()
    for f in run_findings:
        if f.severity == "Blocker":
            if f.finding_code != "PRICE_VARIANCE" or not f.is_overridable or f.id not in overrides:
                raise WorkflowError(
                    409,
                    "APPROVAL_BLOCKED",
                    f"Unresolved blocker '{f.finding_code}' prevents approval.",
                    details={"finding_code": f.finding_code},
                )
            overridden_pv_keys.add((f.invoice_line_id, f.expected_value, f.actual_value))

    # Locking current read of ALL Approved invoices for this PO to prevent concurrent overbilling
    approved_peers = lock_approved_invoices_for_po(
        db, po_id=locked_inv.po_id, exclude_invoice_id=locked_inv.id
    )
    approved_snapshots = tuple(
        ExistingInvoiceSnapshot(
            id=peer.id,
            file_sha256=peer.document.file_sha256 if peer.document else None,
            vendor_id=peer.vendor_id,
            invoice_number_raw=peer.invoice_number_raw,
            normalized_invoice_number=peer.normalized_invoice_number,
            invoice_date=peer.invoice_date,
            grand_total=peer.grand_total,
            status=peer.status,
            po_id=peer.po_id,
            billed_lines=tuple(
                PriorBilledLineSnapshot(
                    po_line_id=ln.matched_po_line_id,
                    item_code=ln.item_code,
                    item_name=ln.item_name,
                    qty=ln.qty,
                )
                for ln in peer.lines
                if ln.is_active and ln.line_type == "ITEM"
            ),
        )
        for peer in approved_peers
    )

    match_input = _build_match_input_from_db(
        db, invoice=locked_inv, evidence_rows=evidence_rows, lines=locked_inv.lines
    )
    vendor = load_vendor_snapshot(db, vendor_id=locked_inv.vendor_id)
    po, delivery_notes = load_po_and_grn_snapshots(db, locked_inv.po_ref_raw)
    hsn_rates = load_hsn_rate_snapshots(db)
    tol_config = load_tolerance_config(db, settings)
    non_approved_existing = load_existing_invoice_snapshots(
        db,
        vendor_id=locked_inv.vendor_id,
        po_id=None,
        file_sha256=match_input.file_sha256,
    )
    merged_existing = approved_snapshots + tuple(
        ex for ex in non_approved_existing if ex.id not in {a.id for a in approved_snapshots}
    )

    fresh_eval = evaluate_invoice_matching(
        invoice=match_input,
        vendor=vendor,
        po=po,
        delivery_notes=delivery_notes,
        hsn_rates=hsn_rates,
        existing_invoices=merged_existing,
        config=tol_config,
        buyer=BuyerContext(),
    )

    unapproved_new_findings = []
    for f in fresh_eval.findings:
        if f.finding_code == "CONFIRMED_DUPLICATE" or f.requires_needs_review:
            unapproved_new_findings.append(f)
        elif f.severity == "Blocker":
            if f.finding_code == "PRICE_VARIANCE" and (f.invoice_line_id, f.expected_value, f.actual_value) in overridden_pv_keys:
                continue
            unapproved_new_findings.append(f)

    if unapproved_new_findings:
        new_run = persist_matching_run(
            db,
            invoice=locked_inv,
            result=fresh_eval,
            trigger_type="MasterDataUpdate",
            triggered_by=auth_ctx.user.id,
            extraction_attempt_id=locked_inv.current_extraction_attempt_id,
        )
        first_blocker = unapproved_new_findings[0]
        append_audit_event(
            db,
            action="APPROVAL_BLOCKED",
            entity_type="invoice",
            entity_id=str(locked_inv.id),
            invoice_id=locked_inv.id,
            actor_id=auth_ctx.user.id,
            actor_role_snapshot=_role_snapshot(auth_ctx),
            reason=first_blocker.explanation,
            after_json={
                "matching_run_id": new_run.id,
                "new_status": locked_inv.status,
                "blocking_code": first_blocker.finding_code,
            },
        )
        db.commit()
        raise WorkflowError(
            409,
            "APPROVAL_BLOCKED",
            f"Approval blocked by rechecked rule '{first_blocker.finding_code}': {first_blocker.explanation}",
            details={
                "finding_code": first_blocker.finding_code,
                "new_status": locked_inv.status,
                "matching_run_version": new_run.version_no,
            },
        )

    validate_transition(locked_inv.status, "Approved")
    now = utc_now()
    locked_inv.status = "Approved"
    locked_inv.approved_by = auth_ctx.user.id
    locked_inv.approved_at = now

    append_audit_event(
        db,
        action="INVOICE_APPROVED",
        entity_type="invoice",
        entity_id=str(locked_inv.id),
        invoice_id=locked_inv.id,
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=_role_snapshot(auth_ctx),
        reason=comment or "Whole invoice approved after deterministic matching verification.",
        before_json={"status": "Matched"},
        after_json={
            "status": "Approved",
            "approved_by": auth_ctx.user.id,
            "approved_at": now.isoformat(),
            "overridden_price_variances": len(overridden_pv_keys),
        },
    )
    db.commit()

    return DecisionResponse(
        invoice_id=locked_inv.id,
        status=locked_inv.status,
        decided_by=auth_ctx.user.id,
        decided_at=now,
        reason=comment,
    )


def reject_invoice(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
    reason: str,
    session_factory: Optional[sessionmaker[Session]] = None,
) -> DecisionResponse:
    """Reject whole invoice with mandatory reason and bounded Error 1213 deadlock retry."""
    _require_service_role(auth_ctx, "Reviewer")
    safe_auth = _snapshot_auth_context(auth_ctx)
    return run_with_deadlock_retry(
        db,
        lambda tx_db: _reject_invoice_once(
            tx_db,
            auth_ctx=safe_auth,
            invoice_id=invoice_id,
            reason=reason,
        ),
        session_factory=session_factory,
        operation_name="reject_invoice",
    )


def _reject_invoice_once(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
    reason: str,
) -> DecisionResponse:
    """Execute one transactional attempt of whole-invoice rejection."""
    _require_service_role(auth_ctx, "Reviewer")
    locked_inv = lock_invoice(db, invoice_id)
    if locked_inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")

    ensure_not_self_approval(uploaded_by=locked_inv.uploaded_by, actor_user_id=auth_ctx.user.id)
    ensure_not_terminal(locked_inv.status, action="reject")
    validate_transition(locked_inv.status, "Rejected")

    prev_status = locked_inv.status
    now = utc_now()
    locked_inv.status = "Rejected"
    locked_inv.rejected_by = auth_ctx.user.id
    locked_inv.rejected_at = now
    locked_inv.rejection_reason = reason

    append_audit_event(
        db,
        action="INVOICE_REJECTED",
        entity_type="invoice",
        entity_id=str(locked_inv.id),
        invoice_id=locked_inv.id,
        actor_id=auth_ctx.user.id,
        actor_role_snapshot=_role_snapshot(auth_ctx),
        reason=reason,
        before_json={"status": prev_status},
        after_json={
            "status": "Rejected",
            "rejected_by": auth_ctx.user.id,
            "rejected_at": now.isoformat(),
            "rejection_reason": reason,
        },
    )
    db.commit()

    return DecisionResponse(
        invoice_id=locked_inv.id,
        status=locked_inv.status,
        decided_by=auth_ctx.user.id,
        decided_at=now,
        reason=reason,
    )


def _assert_can_view(auth_ctx: AuthContext, invoice: Invoice) -> None:
    if not can_view_invoice_record(auth_ctx, uploaded_by=invoice.uploaded_by):
        raise WorkflowError(
            403,
            "INSUFFICIENT_ROLE",
            "You do not have permission to view this invoice record.",
        )


def _to_matching_run_dto(
    run: MatchingRun,
    overrides_by_finding: dict[int, BlockerOverride],
) -> MatchingRunDto:
    finding_dtos: list[MatchingFindingDto] = []
    for f in sorted(run.findings, key=lambda x: x.id):
        ov = overrides_by_finding.get(f.id)
        finding_dtos.append(
            MatchingFindingDto(
                id=f.id,
                matching_run_id=f.matching_run_id,
                invoice_line_id=f.invoice_line_id,
                finding_code=f.finding_code,
                severity=f.severity,
                is_overridable=bool(f.is_overridable),
                is_overridden=ov is not None,
                override=(
                    BlockerOverrideDto(
                        id=ov.id,
                        matching_finding_id=ov.matching_finding_id,
                        reviewer_id=ov.reviewer_id,
                        original_severity=ov.original_severity,
                        overridden_status=ov.overridden_status,
                        reason=ov.reason,
                        evidence_note=ov.evidence_note,
                        evidence_document_path=ov.evidence_document_path,
                        created_at=ov.created_at,
                    )
                    if ov is not None
                    else None
                ),
                expected_value=f.expected_value,
                actual_value=f.actual_value,
                amount_impact=f.amount_impact,
                explanation=f.explanation,
                related_invoice_id=f.related_invoice_id,
                created_at=f.created_at,
            )
        )
    return MatchingRunDto(
        id=run.id,
        version_no=run.version_no,
        extraction_attempt_id=run.extraction_attempt_id,
        triggered_by=run.triggered_by,
        trigger_type=run.trigger_type,
        is_preliminary=bool(run.is_preliminary),
        resulting_status=run.resulting_status,
        rules_version=run.rules_version,
        config_snapshot_json=run.config_snapshot_json,
        created_at=run.created_at,
        findings=finding_dtos,
    )


def get_invoice_list(
    db: Session,
    *,
    auth_ctx: AuthContext,
    status: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    invoice_number: Optional[str] = None,
    vendor_id: Optional[int] = None,
    page: int = 1,
    page_size: int = 20,
) -> InvoiceListResponse:
    """List invoices scoped to Uploader's own records or all records for Reviewer/Admin."""
    _require_service_role(auth_ctx, "Uploader", "Reviewer", "Admin")
    only_uploaded_by: Optional[int] = None
    if "Reviewer" not in auth_ctx.roles and "Admin" not in auth_ctx.roles:
        only_uploaded_by = auth_ctx.user.id

    rows, total = list_invoices_paginated(
        db,
        only_uploaded_by=only_uploaded_by,
        status=status,
        date_from=date_from,
        date_to=date_to,
        invoice_number=invoice_number,
        vendor_id=vendor_id,
        page=page,
        page_size=page_size,
    )
    items = [
        InvoiceListItemDto(
            id=inv.id,
            status=inv.status,
            is_preliminary=bool(inv.is_preliminary),
            uploaded_by=inv.uploaded_by,
            vendor_id=inv.vendor_id,
            vendor_name=vname,
            po_id=inv.po_id,
            po_ref_raw=inv.po_ref_raw,
            invoice_number_raw=inv.invoice_number_raw,
            normalized_invoice_number=inv.normalized_invoice_number,
            invoice_date=inv.invoice_date,
            tax_type=inv.tax_type,
            taxable_value=inv.taxable_value,
            grand_total=inv.grand_total,
            current_extraction_attempt_id=inv.current_extraction_attempt_id,
            current_matching_run_id=inv.current_matching_run_id,
            created_at=inv.created_at,
            updated_at=inv.updated_at,
        )
        for inv, vname in rows
    ]
    return InvoiceListResponse(items=items, total=total, page=page, page_size=page_size)


def get_invoice_detail(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
) -> InvoiceDetailDto:
    """Return full invoice detail including active lines, current findings, overrides, and duplicate info."""
    inv = get_invoice_with_relations(db, invoice_id)
    if inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
    _assert_can_view(auth_ctx, inv)

    vendor = load_vendor_snapshot(db, vendor_id=inv.vendor_id) if inv.vendor_id else None
    active_lines = sorted((ln for ln in inv.lines if ln.is_active), key=lambda x: x.line_no)

    current_run = None
    if inv.current_matching_run_id is not None:
        current_run = next((r for r in inv.matching_runs if r.id == inv.current_matching_run_id), None)

    overrides = (
        get_overrides_by_finding_ids(db, [f.id for f in current_run.findings])
        if current_run is not None
        else {}
    )
    current_run_dto = _to_matching_run_dto(current_run, overrides) if current_run is not None else None
    summary = (
        _summarize_findings(list(current_run.findings), overrides)
        if current_run is not None
        else FindingsSummaryDto()
    )

    confirmed_id = None
    possible_ids: list[int] = []
    if current_run is not None:
        for f in current_run.findings:
            if f.finding_code == "CONFIRMED_DUPLICATE" and f.related_invoice_id is not None:
                confirmed_id = f.related_invoice_id
            elif f.finding_code == "POSSIBLE_DUPLICATE" and f.related_invoice_id is not None:
                possible_ids.append(f.related_invoice_id)

    linked_po_summary = None
    linked_grns = []
    po_row = None
    if inv.po_id is not None:
        po_row = db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.lines),
                selectinload(PurchaseOrder.delivery_notes).selectinload(DeliveryNote.lines),
            )
            .where(PurchaseOrder.id == inv.po_id)
        ).scalar_one_or_none()
    elif inv.po_ref_raw and inv.po_ref_raw.strip():
        po_row = db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.lines),
                selectinload(PurchaseOrder.delivery_notes).selectinload(DeliveryNote.lines),
            )
            .where(PurchaseOrder.po_number == inv.po_ref_raw.strip())
        ).scalar_one_or_none()

    if po_row is not None:
        from app.lifecycle.receiver_service import _aggregate_po_line_receipts, _compute_po_delivery_status
        from app.schemas.invoice_api import LinkedGrnSummaryDto, LinkedPoSummaryDto

        zero_qty = Decimal("0.0000")
        total_ord = sum((Decimal(pl.qty_ordered) for pl in po_row.lines), zero_qty)
        total_acc = zero_qty
        total_rej = zero_qty
        rec_map, acc_map, _ = _aggregate_po_line_receipts(po_row.delivery_notes)
        computed_delivery_status = _compute_po_delivery_status(
            po_row.lines, rec_map, acc_map
        )
        for dn in sorted(po_row.delivery_notes, key=lambda d: (d.received_date, d.id), reverse=True):
            dn_rec = sum((Decimal(dl.qty_received) for dl in dn.lines), zero_qty)
            dn_acc = sum((Decimal(dl.qty_accepted) for dl in dn.lines), zero_qty)
            dn_rej = sum(
                (Decimal(getattr(dl, "qty_rejected", zero_qty) or zero_qty) for dl in dn.lines),
                zero_qty,
            )
            total_acc += dn_acc
            total_rej += dn_rej
            linked_grns.append(
                LinkedGrnSummaryDto(
                    id=dn.id,
                    grn_number=dn.dn_number,
                    received_date=dn.received_date,
                    total_received_qty=f"{dn_rec:.4f}",
                    total_accepted_qty=f"{dn_acc:.4f}",
                    total_rejected_qty=f"{dn_rej:.4f}",
                    remarks=dn.remarks,
                )
            )
        linked_po_summary = LinkedPoSummaryDto(
            id=po_row.id,
            po_number=po_row.po_number,
            po_date=po_row.po_date,
            expected_delivery_date=getattr(po_row, "expected_delivery_date", None),
            status=po_row.status,
            delivery_status=computed_delivery_status,
            total_ordered_qty=f"{total_ord:.4f}",
            total_accepted_qty=f"{total_acc:.4f}",
            total_rejected_qty=f"{total_rej:.4f}",
        )

    return InvoiceDetailDto(
        id=inv.id,
        status=inv.status,
        is_preliminary=bool(inv.is_preliminary),
        uploaded_by=inv.uploaded_by,
        vendor_id=inv.vendor_id,
        vendor_name=vendor.name if vendor else None,
        po_id=inv.po_id,
        po_ref_raw=inv.po_ref_raw,
        invoice_number_raw=inv.invoice_number_raw,
        normalized_invoice_number=inv.normalized_invoice_number,
        invoice_date=inv.invoice_date,
        supplier_gstin_raw=inv.supplier_gstin_raw,
        buyer_gstin_raw=inv.buyer_gstin_raw,
        place_of_supply=inv.place_of_supply,
        tax_type=inv.tax_type,
        taxable_value=inv.taxable_value,
        cgst_amount=inv.cgst_amount,
        sgst_amount=inv.sgst_amount,
        igst_amount=inv.igst_amount,
        round_off_amount=inv.round_off_amount,
        grand_total=inv.grand_total,
        current_extraction_attempt_id=inv.current_extraction_attempt_id,
        current_matching_run_id=inv.current_matching_run_id,
        approved_by=inv.approved_by,
        approved_at=inv.approved_at,
        rejected_by=inv.rejected_by,
        rejected_at=inv.rejected_at,
        rejection_reason=inv.rejection_reason,
        created_at=inv.created_at,
        updated_at=inv.updated_at,
        linked_po_summary=linked_po_summary,
        linked_grns=linked_grns,
        document=UploadedDocumentSummaryDto(
            id=inv.document.id,
            file_sha256=inv.document.file_sha256,
            original_filename=inv.document.original_filename,
            mime_type=inv.document.mime_type,
            file_size_bytes=inv.document.file_size_bytes,
            page_count=inv.document.page_count,
            uploaded_by=inv.document.uploaded_by,
            uploaded_at=inv.document.uploaded_at,
        ),
        lines=[
            InvoiceLineDto(
                id=ln.id,
                version_no=ln.version_no,
                line_no=ln.line_no,
                line_type=ln.line_type,
                item_code=ln.item_code,
                item_name=ln.item_name,
                hsn_code=ln.hsn_code,
                qty=ln.qty,
                unit_price=ln.unit_price,
                gst_rate=ln.gst_rate,
                taxable_amount=ln.taxable_amount,
                tax_amount=ln.tax_amount,
                line_total=ln.line_total,
                matched_po_line_id=ln.matched_po_line_id,
                match_confidence=ln.match_confidence,
                is_human_corrected=bool(ln.is_human_corrected),
                is_active=bool(ln.is_active),
            )
            for ln in active_lines
        ],
        all_line_versions_count=len({ln.version_no for ln in inv.lines}),
        current_matching_run=current_run_dto,
        findings_summary=summary,
        duplicate_info=DuplicateSummaryDto(
            is_duplicate_status=(inv.status == "Duplicate"),
            confirmed_duplicate_of_invoice_id=confirmed_id,
            possible_duplicate_invoice_ids=possible_ids,
        ),
    )


def get_invoice_pdf_bytes(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
) -> tuple[bytes, str]:
    """Stream private PDF bytes cleanly without ever revealing filesystem paths."""
    pair = get_document_by_invoice_id(db, invoice_id)
    if pair is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
    inv, doc = pair
    _assert_can_view(auth_ctx, inv)

    try:
        raw_bytes = read_stored_pdf_bytes(settings, doc.storage_path)
    except FileNotFoundError as exc:
        raise WorkflowError(404, "NOT_FOUND", "Stored PDF file could not be located.") from exc
    return raw_bytes, f"invoice-{inv.id}.pdf"


def get_invoice_evidence_and_candidates(
    db: Session,
    *,
    auth_ctx: AuthContext,
    settings: Settings,
    invoice_id: int,
) -> InvoiceEvidenceResponse:
    """Return current extraction field evidence, RapidFuzz PO candidates, and correction history."""
    inv = get_invoice_with_relations(db, invoice_id)
    if inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
    _assert_can_view(auth_ctx, inv)

    ev_rows = (
        get_evidence_for_attempt(
            db, invoice_id=inv.id, extraction_attempt_id=inv.current_extraction_attempt_id
        )
        if inv.current_extraction_attempt_id is not None
        else []
    )
    ev_map = {ev.field_path: ev for ev in ev_rows}
    corr_rows = get_corrections_for_invoice(db, inv.id)

    line_candidates: list[LineCandidateMatchesDto] = []
    po, _dns = load_po_and_grn_snapshots(db, inv.po_ref_raw)
    tol_cfg = load_tolerance_config(db, settings)
    active_lines = sorted((ln for ln in inv.lines if ln.is_active), key=lambda x: x.line_no)
    if po is not None:
        for ln in active_lines:
            if ln.line_type != "ITEM":
                continue
            confirm_ev = ev_map.get(f"lines[{ln.line_no}].matched_po_line_id")
            explicit_po_id: Optional[int] = None
            if (
                confirm_ev is not None
                and confirm_ev.grounding_status == "HumanConfirmed"
                and ln.matched_po_line_id is not None
                and confirm_ev.extracted_value == str(ln.matched_po_line_id)
            ):
                explicit_po_id = ln.matched_po_line_id
            lm_res, _matched_pl, _findings = resolve_invoice_line_to_po(
                InvoiceLineInput(
                    line_no=ln.line_no,
                    line_type="ITEM",
                    item_code=ln.item_code,
                    item_name=ln.item_name,
                    hsn_code=ln.hsn_code,
                    qty=ln.qty,
                    unit_price=ln.unit_price,
                    gst_rate=ln.gst_rate,
                    taxable_amount=ln.taxable_amount,
                    tax_amount=ln.tax_amount,
                    line_total=ln.line_total,
                    db_line_id=ln.id,
                    confirmed_po_line_id=explicit_po_id,
                ),
                po.lines,
                tol_cfg,
            )
            is_human_confirmed = (
                explicit_po_id is not None and lm_res.matched_po_line_id == explicit_po_id
            )
            candidates_out = lm_res.candidates
            if is_human_confirmed and not candidates_out:
                fuzzy_res, _, _ = resolve_invoice_line_to_po(
                    InvoiceLineInput(
                        line_no=ln.line_no,
                        line_type="ITEM",
                        item_code=ln.item_code,
                        item_name=ln.item_name,
                        hsn_code=ln.hsn_code,
                        qty=ln.qty,
                        unit_price=ln.unit_price,
                        gst_rate=ln.gst_rate,
                        taxable_amount=ln.taxable_amount,
                        tax_amount=ln.tax_amount,
                        line_total=ln.line_total,
                        db_line_id=ln.id,
                    ),
                    po.lines,
                    tol_cfg,
                )
                candidates_out = fuzzy_res.candidates
            line_candidates.append(
                LineCandidateMatchesDto(
                    line_no=ln.line_no,
                    item_name=ln.item_name,
                    matched_po_line_id=(
                        ln.matched_po_line_id if is_human_confirmed else lm_res.matched_po_line_id
                    ),
                    identity_status=lm_res.identity_status,
                    is_human_confirmed_match=is_human_confirmed,
                    candidates=[
                        RapidFuzzCandidateDto(
                            po_line_id=c.po_line_id,
                            item_code=c.item_code,
                            item_name=c.item_name,
                            hsn_code=c.hsn_code,
                            similarity_score=c.similarity_score,
                        )
                        for c in candidates_out
                    ],
                )
            )

    return InvoiceEvidenceResponse(
        invoice_id=inv.id,
        current_extraction_attempt_id=inv.current_extraction_attempt_id,
        evidence=[
            FieldEvidenceDto(
                id=ev.id,
                extraction_attempt_id=ev.extraction_attempt_id,
                field_path=ev.field_path,
                extracted_value=ev.extracted_value,
                page_number=ev.page_number,
                supporting_quote=ev.supporting_quote,
                grounding_status=ev.grounding_status,
                label_proximity_passed=ev.label_proximity_passed,
                confidence_score=ev.confidence_score,
                is_human_corrected=bool(ev.is_human_corrected),
                corrected_from_value=ev.corrected_from_value,
                verified_by=ev.verified_by,
                verified_at=ev.verified_at,
            )
            for ev in ev_rows
        ],
        line_candidates=line_candidates,
        correction_history=[
            FieldCorrectionHistoryDto(
                id=c.id,
                field_path=c.field_path,
                previous_value=c.previous_value,
                new_value=c.new_value,
                previous_attempt_id=c.previous_attempt_id,
                corrected_by=c.corrected_by,
                reason=c.reason,
                created_at=c.created_at,
            )
            for c in corr_rows
        ],
    )


def get_invoice_extraction_status(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
) -> InvoiceExtractionStatusResponse:
    """Return versioned extraction attempts (masking raw LLM JSON for Uploader-only users)."""
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
    _assert_can_view(auth_ctx, inv)

    can_see_raw = ("Reviewer" in auth_ctx.roles) or ("Admin" in auth_ctx.roles)
    attempts = get_extraction_attempts_for_invoice(db, inv.id)
    return InvoiceExtractionStatusResponse(
        invoice_id=inv.id,
        invoice_status=inv.status,
        is_preliminary=bool(inv.is_preliminary),
        current_extraction_attempt_id=inv.current_extraction_attempt_id,
        attempts=[
            ExtractionAttemptDto(
                id=a.id,
                attempt_no=a.attempt_no,
                provider=a.provider,
                model_name=a.model_name,
                prompt_version=a.prompt_version,
                status=a.status,
                retry_count=a.retry_count,
                prompt_tokens=a.prompt_tokens,
                completion_tokens=a.completion_tokens,
                latency_ms=a.latency_ms,
                error_message=a.error_message,
                raw_response_json=a.raw_response_json if can_see_raw else None,
                created_at=a.created_at,
            )
            for a in attempts
        ],
    )


def get_invoice_matching_runs(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
) -> MatchingRunsResponse:
    """Return all historical versioned matching runs, findings, and overrides."""
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
    _assert_can_view(auth_ctx, inv)

    runs = get_matching_runs_for_invoice(db, inv.id)
    all_finding_ids = [f.id for r in runs for f in r.findings]
    overrides = get_overrides_by_finding_ids(db, all_finding_ids)
    return MatchingRunsResponse(
        invoice_id=inv.id,
        current_matching_run_id=inv.current_matching_run_id,
        runs=[_to_matching_run_dto(r, overrides) for r in runs],
    )


def get_invoice_audit_history(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: int,
    page: int = 1,
    page_size: int = 50,
) -> AuditLogListResponse:
    """Return hash-chained audit timeline scoped to an invoice."""
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise WorkflowError(404, "NOT_FOUND", f"Invoice #{invoice_id} was not found.")
    _assert_can_view(auth_ctx, inv)

    rows, total = get_audit_events_paginated(db, invoice_id=inv.id, page=page, page_size=page_size)
    return _to_audit_list_response(rows, total=total, page=page, page_size=page_size)


def get_global_audit_logs(
    db: Session,
    *,
    auth_ctx: AuthContext,
    invoice_id: Optional[int] = None,
    action: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> AuditLogListResponse:
    """Return paginated system audit logs (Admin-only service & route)."""
    _require_service_role(auth_ctx, "Admin")
    rows, total = get_audit_events_paginated(
        db, invoice_id=invoice_id, action=action, page=page, page_size=page_size
    )
    return _to_audit_list_response(rows, total=total, page=page, page_size=page_size)


def _to_audit_list_response(
    rows: list[AuditEvent],
    *,
    total: int,
    page: int,
    page_size: int,
) -> AuditLogListResponse:
    return AuditLogListResponse(
        items=[
            AuditEventDto(
                id=ev.id,
                sequence_no=ev.sequence_no,
                invoice_id=ev.invoice_id,
                actor_id=ev.actor_id,
                actor_role_snapshot=ev.actor_role_snapshot,
                action=ev.action,
                entity_type=ev.entity_type,
                entity_id=ev.entity_id,
                reason=ev.reason,
                before_json=ev.before_json,
                after_json=ev.after_json,
                prev_hash=ev.prev_hash,
                event_hash=ev.event_hash,
                created_at=ev.created_at,
            )
            for ev in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
