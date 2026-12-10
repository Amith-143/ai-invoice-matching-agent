"""End-to-end Stage 4 pipeline: validate PDF -> extract via LLM adapter -> ground deterministically."""

from __future__ import annotations

import logging
from typing import Optional

from app.core.config import Settings, get_settings
from app.core.security import sha256_hex
from app.extraction.grounding import (
    build_invoice_match_input,
    validate_and_normalize_extraction,
    verify_extraction_grounding,
)
from app.extraction.llm_adapter import BaseExtractor, build_extractor
from app.extraction.pdf_reader import read_pdf_bytes
from app.matching.contracts import InvoiceMatchInput
from app.schemas.extraction import Stage4PipelineResult

logger = logging.getLogger(__name__)


def run_extraction_pipeline(
    raw_bytes: bytes,
    *,
    filename: Optional[str] = None,
    content_type: Optional[str] = None,
    extractor: Optional[BaseExtractor] = None,
    settings: Optional[Settings] = None,
    invoice_id: Optional[int] = None,
) -> tuple[Stage4PipelineResult, Optional[InvoiceMatchInput]]:
    """Execute Stage 4 validation, structured extraction, and evidence grounding.

    Never auto-approves or computes final PO/GRN matching decisions.
    """
    cfg = settings or get_settings()
    file_sha = sha256_hex(raw_bytes) if raw_bytes else sha256_hex(b"")

    document, pdf_validation = read_pdf_bytes(
        raw_bytes,
        filename=filename,
        content_type=content_type,
        settings=cfg,
    )
    if not pdf_validation.is_valid or document is None:
        logger.warning(
            "PDF validation rejected uploaded document",
            extra={
                "extra_data": {
                    "file_sha256": file_sha,
                    "rejection_code": pdf_validation.rejection_code,
                    "file_size_bytes": pdf_validation.file_size_bytes,
                    "page_count": pdf_validation.page_count,
                }
            },
        )
        failed_result = Stage4PipelineResult(
            file_sha256=file_sha,
            pdf_validation=pdf_validation,
            extraction_succeeded=False,
            recommended_status="Extraction Failed",
            failure_category="NONE",
            error_message=pdf_validation.rejection_reason,
            review_reasons=(),
            is_preliminary=True,
        )
        failed_match_input = InvoiceMatchInput(
            invoice_id=invoice_id,
            file_sha256=file_sha,
            extraction_succeeded=False,
            extraction_error=pdf_validation.rejection_reason,
            has_ungrounded_critical_fields=True,
        )
        return failed_result, failed_match_input

    active_extractor = extractor or build_extractor(cfg)
    envelope = active_extractor.extract(document)

    if not envelope.succeeded or envelope.payload is None:
        logger.warning(
            "LLM invoice extraction failed",
            extra={
                "extra_data": {
                    "file_sha256": document.file_sha256,
                    "provider": envelope.provider,
                    "model_name": envelope.model_name,
                    "prompt_version": envelope.prompt_version,
                    "retry_count": envelope.retry_count,
                    "latency_ms": envelope.latency_ms,
                    "failure_category": envelope.failure_category,
                }
            },
        )
        failed_result = Stage4PipelineResult(
            file_sha256=document.file_sha256,
            pdf_validation=pdf_validation,
            extraction_succeeded=False,
            recommended_status="Extraction Failed",
            failure_category=envelope.failure_category,
            error_message=envelope.error_message,
            envelope=envelope,
            review_reasons=(),
            is_preliminary=True,
        )
        failed_match_input = InvoiceMatchInput(
            invoice_id=invoice_id,
            file_sha256=document.file_sha256,
            extraction_succeeded=False,
            extraction_error=envelope.error_message or envelope.failure_category,
            has_ungrounded_critical_fields=True,
        )
        return failed_result, failed_match_input

    header, lines = validate_and_normalize_extraction(envelope.payload)
    grounding = verify_extraction_grounding(document, envelope.payload, header)

    review_reasons: list[str] = []
    review_reasons.extend(pdf_validation.review_reasons)
    review_reasons.extend(header.parse_errors)
    for ln in lines:
        review_reasons.extend(ln.parse_errors)
        if ln.discount_amount is not None and ln.discount_amount > 0:
            review_reasons.append(
                f"Line {ln.line_no} has discount_amount={ln.discount_amount}; routed to Needs Review because v1 matching schema does not model line-level discounts separately."
            )
    review_reasons.extend(grounding.needs_review_reasons)

    needs_review = len(review_reasons) > 0
    recommended_status = "Needs Review" if needs_review else "Extracted"
    is_preliminary = needs_review

    match_input = build_invoice_match_input(
        invoice_id=invoice_id,
        file_sha256=document.file_sha256,
        header=header,
        lines=lines,
        grounding=grounding,
        has_validation_review=bool(pdf_validation.needs_review),
    )

    logger.info(
        "Stage 4 extraction and grounding completed",
        extra={
            "extra_data": {
                "file_sha256": document.file_sha256,
                "provider": envelope.provider,
                "model_name": envelope.model_name,
                "prompt_version": envelope.prompt_version,
                "retry_count": envelope.retry_count,
                "prompt_tokens": envelope.prompt_tokens,
                "completion_tokens": envelope.completion_tokens,
                "latency_ms": envelope.latency_ms,
                "recommended_status": recommended_status,
                "verified_count": grounding.verified_count,
                "failed_count": grounding.failed_count,
                "missing_count": grounding.missing_count,
            }
        },
    )

    return (
        Stage4PipelineResult(
            file_sha256=document.file_sha256,
            pdf_validation=pdf_validation,
            extraction_succeeded=True,
            recommended_status=recommended_status,
            failure_category="NONE",
            envelope=envelope,
            validated_header=header,
            validated_lines=lines,
            grounding=grounding,
            review_reasons=tuple(review_reasons),
            is_preliminary=is_preliminary,
        ),
        match_input,
    )
