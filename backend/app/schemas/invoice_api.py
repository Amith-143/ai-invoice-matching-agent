"""Strict Pydantic request/response schemas for Stage 5 invoice lifecycle APIs."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator


def _serialize_decimal_2(value: Optional[Decimal]) -> Optional[str]:
    return f"{value:.2f}" if value is not None else None


def _serialize_decimal_4(value: Optional[Decimal]) -> Optional[str]:
    return f"{value:.4f}" if value is not None else None


ApiMoneyStr = Annotated[Optional[Decimal], PlainSerializer(_serialize_decimal_2, return_type=Optional[str])]
ApiQtyPriceStr = Annotated[Optional[Decimal], PlainSerializer(_serialize_decimal_4, return_type=Optional[str])]


class FindingsSummaryDto(BaseModel):
    blockers: int = 0
    unresolved_blockers: int = 0
    overridden_blockers: int = 0
    warnings: int = 0
    info: int = 0


class InvoiceUploadResponse(BaseModel):
    invoice_id: int
    deduplicated: bool
    status: str
    is_preliminary: bool
    file_sha256: str
    extraction_attempt_no: Optional[int] = None
    matching_run_version: Optional[int] = None
    findings_summary: FindingsSummaryDto = Field(default_factory=FindingsSummaryDto)
    message: str


class InvoiceListItemDto(BaseModel):
    id: int
    status: str
    is_preliminary: bool
    uploaded_by: int
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    po_id: Optional[int] = None
    po_ref_raw: Optional[str] = None
    invoice_number_raw: Optional[str] = None
    normalized_invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    tax_type: Optional[str] = None
    taxable_value: ApiMoneyStr = None
    grand_total: ApiMoneyStr = None
    current_extraction_attempt_id: Optional[int] = None
    current_matching_run_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class InvoiceListResponse(BaseModel):
    items: list[InvoiceListItemDto]
    total: int
    page: int
    page_size: int


class InvoiceLineDto(BaseModel):
    id: int
    version_no: int
    line_no: int
    line_type: str
    item_code: Optional[str] = None
    item_name: str
    hsn_code: Optional[str] = None
    qty: ApiQtyPriceStr = None
    unit_price: ApiQtyPriceStr = None
    gst_rate: ApiMoneyStr = None
    taxable_amount: ApiMoneyStr = None
    tax_amount: ApiMoneyStr = None
    line_total: ApiMoneyStr = None
    matched_po_line_id: Optional[int] = None
    match_confidence: ApiMoneyStr = None
    is_human_corrected: bool
    is_active: bool


class BlockerOverrideDto(BaseModel):
    id: int
    matching_finding_id: int
    reviewer_id: int
    original_severity: str
    overridden_status: str
    reason: str
    evidence_note: str
    evidence_document_path: Optional[str] = None
    created_at: datetime


class MatchingFindingDto(BaseModel):
    id: int
    matching_run_id: int
    invoice_line_id: Optional[int] = None
    finding_code: str
    severity: str
    is_overridable: bool
    is_overridden: bool = False
    override: Optional[BlockerOverrideDto] = None
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    amount_impact: ApiMoneyStr = None
    explanation: str
    related_invoice_id: Optional[int] = None
    created_at: datetime


class MatchingRunDto(BaseModel):
    id: int
    version_no: int
    extraction_attempt_id: Optional[int] = None
    triggered_by: Optional[int] = None
    trigger_type: str
    is_preliminary: bool
    resulting_status: str
    rules_version: str
    config_snapshot_json: dict[str, Any]
    created_at: datetime
    findings: list[MatchingFindingDto] = Field(default_factory=list)


class DuplicateSummaryDto(BaseModel):
    is_duplicate_status: bool = False
    exact_sha256_match_invoice_id: Optional[int] = None
    confirmed_duplicate_of_invoice_id: Optional[int] = None
    possible_duplicate_invoice_ids: list[int] = Field(default_factory=list)


class LinkedGrnSummaryDto(BaseModel):
    id: int
    grn_number: str
    received_date: date
    total_received_qty: str
    total_accepted_qty: str
    total_rejected_qty: str
    remarks: Optional[str] = None


class LinkedPoSummaryDto(BaseModel):
    id: int
    po_number: str
    po_date: date
    expected_delivery_date: Optional[date] = None
    status: str
    delivery_status: str
    total_ordered_qty: str
    total_accepted_qty: str
    total_rejected_qty: str


class UploadedDocumentSummaryDto(BaseModel):
    id: int
    file_sha256: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    page_count: Optional[int] = None
    uploaded_by: int
    uploaded_at: datetime


class InvoiceDetailDto(BaseModel):
    id: int
    status: str
    is_preliminary: bool
    uploaded_by: int
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    po_id: Optional[int] = None
    po_ref_raw: Optional[str] = None
    invoice_number_raw: Optional[str] = None
    normalized_invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    supplier_gstin_raw: Optional[str] = None
    buyer_gstin_raw: Optional[str] = None
    place_of_supply: Optional[str] = None
    tax_type: Optional[str] = None
    taxable_value: ApiMoneyStr = None
    cgst_amount: ApiMoneyStr = None
    sgst_amount: ApiMoneyStr = None
    igst_amount: ApiMoneyStr = None
    round_off_amount: ApiMoneyStr = None
    grand_total: ApiMoneyStr = None
    current_extraction_attempt_id: Optional[int] = None
    current_matching_run_id: Optional[int] = None
    approved_by: Optional[int] = None
    approved_at: Optional[datetime] = None
    rejected_by: Optional[int] = None
    rejected_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    document: UploadedDocumentSummaryDto
    lines: list[InvoiceLineDto] = Field(default_factory=list)
    all_line_versions_count: int = 0
    current_matching_run: Optional[MatchingRunDto] = None
    findings_summary: FindingsSummaryDto = Field(default_factory=FindingsSummaryDto)
    duplicate_info: DuplicateSummaryDto = Field(default_factory=DuplicateSummaryDto)
    linked_po_summary: Optional[LinkedPoSummaryDto] = None
    linked_grns: list[LinkedGrnSummaryDto] = Field(default_factory=list)


class FieldEvidenceDto(BaseModel):
    id: int
    extraction_attempt_id: int
    field_path: str
    extracted_value: Optional[str] = None
    page_number: Optional[int] = None
    supporting_quote: Optional[str] = None
    grounding_status: str
    label_proximity_passed: Optional[bool] = None
    confidence_score: ApiQtyPriceStr = None
    is_human_corrected: bool
    corrected_from_value: Optional[str] = None
    verified_by: Optional[int] = None
    verified_at: Optional[datetime] = None


class RapidFuzzCandidateDto(BaseModel):
    po_line_id: int
    item_code: Optional[str] = None
    item_name: str
    hsn_code: str
    similarity_score: int


class LineCandidateMatchesDto(BaseModel):
    line_no: int
    item_name: str
    matched_po_line_id: Optional[int] = None
    is_human_confirmed_match: bool = False
    identity_status: str
    candidates: list[RapidFuzzCandidateDto] = Field(default_factory=list)


class FieldCorrectionHistoryDto(BaseModel):
    id: int
    field_path: str
    previous_value: Optional[str] = None
    new_value: Optional[str] = None
    previous_attempt_id: Optional[int] = None
    corrected_by: int
    reason: Optional[str] = None
    created_at: datetime


class InvoiceEvidenceResponse(BaseModel):
    invoice_id: int
    current_extraction_attempt_id: Optional[int] = None
    evidence: list[FieldEvidenceDto] = Field(default_factory=list)
    line_candidates: list[LineCandidateMatchesDto] = Field(default_factory=list)
    correction_history: list[FieldCorrectionHistoryDto] = Field(default_factory=list)


class ExtractionAttemptDto(BaseModel):
    id: int
    attempt_no: int
    provider: str
    model_name: str
    prompt_version: str
    status: str
    retry_count: int
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    latency_ms: Optional[int] = None
    error_message: Optional[str] = None
    raw_response_json: Optional[dict[str, Any]] = None
    created_at: datetime


class InvoiceExtractionStatusResponse(BaseModel):
    invoice_id: int
    invoice_status: str
    is_preliminary: bool
    current_extraction_attempt_id: Optional[int] = None
    attempts: list[ExtractionAttemptDto] = Field(default_factory=list)


class MatchingRunsResponse(BaseModel):
    invoice_id: int
    current_matching_run_id: Optional[int] = None
    runs: list[MatchingRunDto] = Field(default_factory=list)


class AuditEventDto(BaseModel):
    id: int
    sequence_no: int
    invoice_id: Optional[int] = None
    actor_id: Optional[int] = None
    actor_role_snapshot: str
    action: str
    entity_type: str
    entity_id: str
    reason: Optional[str] = None
    before_json: Optional[dict[str, Any]] = None
    after_json: Optional[dict[str, Any]] = None
    prev_hash: str
    event_hash: str
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: list[AuditEventDto]
    total: int
    page: int
    page_size: int


class FieldCorrectionItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_path: str = Field(min_length=1, max_length=120)
    new_value: Optional[str] = None
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_reason_non_blank(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Correction reason must not be blank.")
        return trimmed


class ApplyCorrectionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corrections: list[FieldCorrectionItemRequest] = Field(min_length=1, max_length=50)


class CorrectionResponse(BaseModel):
    invoice_id: int
    status: str
    is_preliminary: bool
    new_extraction_attempt_no: int
    new_line_version_no: int
    matching_run_version: int
    corrections_applied: int
    findings_summary: FindingsSummaryDto


class ReprocessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["auto", "extraction", "matching"] = "auto"
    reason: Optional[str] = Field(default=None, max_length=1000)


class ReprocessResponse(BaseModel):
    invoice_id: int
    mode_executed: Literal["extraction", "matching"]
    status: str
    is_preliminary: bool
    preserved_prior_extraction: bool = False
    extraction_attempt_no: Optional[int] = None
    matching_run_version: Optional[int] = None
    findings_summary: FindingsSummaryDto = Field(default_factory=FindingsSummaryDto)
    message: str


class CreateOverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    matching_finding_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=2000)
    evidence_note: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", "evidence_note")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Field must not be blank.")
        return trimmed


class OverrideResponse(BaseModel):
    invoice_id: int
    override: BlockerOverrideDto
    status: str
    is_preliminary: bool
    findings_summary: FindingsSummaryDto


class ApproveInvoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: Optional[str] = Field(default=None, max_length=1000)


class RejectInvoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Rejection reason must not be blank.")
        return trimmed


class DecisionResponse(BaseModel):
    invoice_id: int
    status: str
    decided_by: int
    decided_at: datetime
    reason: Optional[str] = None
