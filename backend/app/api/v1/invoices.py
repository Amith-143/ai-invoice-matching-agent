"""Stage 5 invoice lifecycle REST endpoints (/api/v1/invoices/*)."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    get_app_settings,
    get_current_user,
    get_db,
    require_roles,
    require_roles_with_csrf,
)
from app.auth.service import AuthContext
from app.core.config import Settings
from app.extraction.llm_adapter import BaseExtractor
from app.lifecycle import invoice_service
from app.lifecycle.state_machine import WorkflowError
from app.schemas.invoice_api import (
    ApplyCorrectionsRequest,
    ApproveInvoiceRequest,
    AuditLogListResponse,
    CorrectionResponse,
    CreateOverrideRequest,
    DecisionResponse,
    InvoiceDetailDto,
    InvoiceEvidenceResponse,
    InvoiceExtractionStatusResponse,
    InvoiceListResponse,
    InvoiceUploadResponse,
    MatchingRunsResponse,
    OverrideResponse,
    RejectInvoiceRequest,
    ReprocessRequest,
    ReprocessResponse,
)

router = APIRouter(prefix="/invoices", tags=["invoices"])

UPLOAD_READ_CHUNK_BYTES = 65536


def _get_extractor_override(request: Request) -> Optional[BaseExtractor]:
    return getattr(request.app.state, "extractor_override", None)


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    """Stream multipart file upload in bounded chunks to prevent memory exhaustion."""
    buf = bytearray()
    while True:
        chunk = await upload.read(UPLOAD_READ_CHUNK_BYTES)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise WorkflowError(
                422,
                "UNSUPPORTED_PDF",
                f"Uploaded PDF exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
                details={"rejection_code": "PDF_TOO_LARGE"},
            )
    return bytes(buf)


@router.post("/upload", response_model=InvoiceUploadResponse)
async def upload_invoice(
    request: Request,
    file: UploadFile = File(...),
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Uploader")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Upload supplier PDF, deduplicate SHA-256 safely, extract, ground, and match."""
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    raw_bytes = await _read_bounded_upload(file, max_bytes)
    payload, created = invoice_service.upload_and_process_invoice(
        db,
        auth_ctx=auth_ctx,
        settings=settings,
        raw_bytes=raw_bytes,
        filename=file.filename,
        content_type=file.content_type,
        extractor=_get_extractor_override(request),
        session_factory=getattr(request.app.state, "session_factory", None),
    )
    return JSONResponse(
        status_code=201 if created else 200,
        content=payload.model_dump(mode="json"),
    )


@router.get("", response_model=InvoiceListResponse)
def list_invoices(
    status: Optional[str] = Query(default=None, max_length=40),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    invoice_number: Optional[str] = Query(default=None, max_length=80),
    vendor_id: Optional[int] = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    auth_ctx: AuthContext = Depends(require_roles("Uploader", "Reviewer", "Admin")),
    db: Session = Depends(get_db),
) -> InvoiceListResponse:
    """List paginated invoices filtered by role visibility scope."""
    return invoice_service.get_invoice_list(
        db,
        auth_ctx=auth_ctx,
        status=status,
        date_from=date_from,
        date_to=date_to,
        invoice_number=invoice_number,
        vendor_id=vendor_id,
        page=page,
        page_size=page_size,
    )


@router.get("/{invoice_id}", response_model=InvoiceDetailDto)
def get_invoice_detail(
    invoice_id: int,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvoiceDetailDto:
    """Get full invoice detail, active lines, current matching run, and duplicate info."""
    return invoice_service.get_invoice_detail(db, auth_ctx=auth_ctx, invoice_id=invoice_id)


@router.get("/{invoice_id}/pdf")
def download_invoice_pdf(
    invoice_id: int,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Stream original uploaded PDF inline from private storage for authorized users."""
    raw_bytes, safe_download_name = invoice_service.get_invoice_pdf_bytes(
        db,
        auth_ctx=auth_ctx,
        settings=settings,
        invoice_id=invoice_id,
    )
    return Response(
        content=raw_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_download_name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{invoice_id}/evidence", response_model=InvoiceEvidenceResponse)
def get_invoice_evidence(
    invoice_id: int,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> InvoiceEvidenceResponse:
    """Return extracted field quotes, grounding statuses, RapidFuzz candidates, and corrections."""
    return invoice_service.get_invoice_evidence_and_candidates(
        db,
        auth_ctx=auth_ctx,
        settings=settings,
        invoice_id=invoice_id,
    )


@router.get("/{invoice_id}/extraction-status", response_model=InvoiceExtractionStatusResponse)
def get_invoice_extraction_status(
    invoice_id: int,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvoiceExtractionStatusResponse:
    """Return extraction attempt history (raw JSON visible only to Reviewer/Admin)."""
    return invoice_service.get_invoice_extraction_status(
        db, auth_ctx=auth_ctx, invoice_id=invoice_id
    )


@router.get("/{invoice_id}/matching-runs", response_model=MatchingRunsResponse)
def get_invoice_matching_runs(
    invoice_id: int,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MatchingRunsResponse:
    """Return versioned matching runs, historical findings, and override details."""
    return invoice_service.get_invoice_matching_runs(
        db, auth_ctx=auth_ctx, invoice_id=invoice_id
    )


@router.get("/{invoice_id}/audit", response_model=AuditLogListResponse)
def get_invoice_audit_history(
    invoice_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """Return hash-chained audit timeline scoped to this invoice."""
    return invoice_service.get_invoice_audit_history(
        db, auth_ctx=auth_ctx, invoice_id=invoice_id, page=page, page_size=page_size
    )


@router.post("/{invoice_id}/corrections", response_model=CorrectionResponse)
def correct_invoice_fields(
    invoice_id: int,
    payload: ApplyCorrectionsRequest,
    request: Request,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Reviewer")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> CorrectionResponse:
    """Apply versioned Reviewer field corrections and re-run deterministic matching."""
    return invoice_service.apply_field_corrections(
        db,
        auth_ctx=auth_ctx,
        settings=settings,
        invoice_id=invoice_id,
        payload=payload,
        session_factory=getattr(request.app.state, "session_factory", None),
    )


@router.post("/{invoice_id}/reprocess", response_model=ReprocessResponse)
def reprocess_invoice(
    invoice_id: int,
    request: Request,
    payload: Optional[ReprocessRequest] = None,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Uploader", "Reviewer")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> ReprocessResponse:
    """Reprocess Extraction Failed invoice (Uploader own / Reviewer) or re-run rules (Reviewer)."""
    req = payload or ReprocessRequest()
    return invoice_service.reprocess_invoice(
        db,
        auth_ctx=auth_ctx,
        settings=settings,
        invoice_id=invoice_id,
        mode=req.mode,
        reason=req.reason,
        extractor=_get_extractor_override(request),
        session_factory=getattr(request.app.state, "session_factory", None),
    )


@router.post("/{invoice_id}/overrides", response_model=OverrideResponse)
def override_invoice_finding(
    invoice_id: int,
    payload: CreateOverrideRequest,
    request: Request,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Reviewer")),
    db: Session = Depends(get_db),
) -> OverrideResponse:
    """Override an eligible PRICE_VARIANCE Blocker with mandatory reason and evidence."""
    return invoice_service.override_price_variance_blocker(
        db,
        auth_ctx=auth_ctx,
        invoice_id=invoice_id,
        matching_finding_id=payload.matching_finding_id,
        reason=payload.reason,
        evidence_note=payload.evidence_note,
        session_factory=getattr(request.app.state, "session_factory", None),
    )


@router.post("/{invoice_id}/approve", response_model=DecisionResponse)
def approve_invoice(
    invoice_id: int,
    request: Request,
    payload: Optional[ApproveInvoiceRequest] = None,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Reviewer")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DecisionResponse:
    """Approve whole invoice inside PO/Invoice lock with transactional cumulative qty recheck."""
    return invoice_service.approve_invoice(
        db,
        auth_ctx=auth_ctx,
        settings=settings,
        invoice_id=invoice_id,
        comment=payload.comment if payload else None,
        session_factory=getattr(request.app.state, "session_factory", None),
    )


@router.post("/{invoice_id}/reject", response_model=DecisionResponse)
def reject_invoice(
    invoice_id: int,
    payload: RejectInvoiceRequest,
    request: Request,
    auth_ctx: AuthContext = Depends(require_roles_with_csrf("Reviewer")),
    db: Session = Depends(get_db),
) -> DecisionResponse:
    """Reject whole invoice with mandatory reason while preserving history."""
    return invoice_service.reject_invoice(
        db,
        auth_ctx=auth_ctx,
        invoice_id=invoice_id,
        reason=payload.reason,
        session_factory=getattr(request.app.state, "session_factory", None),
    )
