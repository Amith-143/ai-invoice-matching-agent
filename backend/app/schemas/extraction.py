"""Strict Pydantic schemas and deterministic conversions for Stage 4 PDF extraction and grounding."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.matching.contracts import GroundingState, LineType, TaxType

PROMPT_VERSION = "stage4-extract-v1.0"

PdfRejectionCode = Literal[
    "PDF_EMPTY_FILE",
    "PDF_TOO_LARGE",
    "PDF_INVALID_EXTENSION_OR_MIME",
    "PDF_INVALID_HEADER",
    "PDF_PASSWORD_PROTECTED",
    "PDF_CORRUPTED",
    "PDF_UNSAFE_STRUCTURE",
    "PDF_DECOMPRESSION_BOMB",
    "PDF_PARSE_TIMEOUT",
    "PDF_EMPTY_NO_PAGES",
    "PDF_PAGE_LIMIT_EXCEEDED",
    "PDF_SCANNED_IMAGE_ONLY",
    "PDF_NO_EXTRACTABLE_TEXT",
]

ExtractionFailureCategory = Literal[
    "NONE",
    "MISSING_API_KEY",
    "TIMEOUT",
    "RATE_LIMIT",
    "PROVIDER_ERROR",
    "MALFORMED_JSON",
    "SCHEMA_VALIDATION_ERROR",
    "UNSUPPORTED_PROVIDER",
]


class PdfValidationResult(BaseModel):
    """Outcome of pre-extraction PDF safety and readability validation."""

    model_config = ConfigDict(frozen=True)

    is_valid: bool
    rejection_code: Optional[PdfRejectionCode] = None
    rejection_reason: Optional[str] = None
    needs_review: bool = False
    review_reasons: tuple[str, ...] = ()
    file_size_bytes: int = 0
    page_count: int = 0
    total_text_chars: int = 0
    total_words: int = 0
    total_images: int = 0
    is_scanned_image_only: bool = False
    layout_reliable: bool = True


class PdfWordToken(BaseModel):
    """Word bounding token extracted by pdfplumber on a single page."""

    model_config = ConfigDict(frozen=True)

    text: str
    x0: float
    top: float
    x1: float
    bottom: float


class PdfPageContent(BaseModel):
    """Extracted text, layout words, and table rows for one PDF page (1-indexed)."""

    model_config = ConfigDict(frozen=True)

    page_number: int = Field(ge=1)
    raw_text: str
    normalized_text: str
    tables: tuple[tuple[tuple[str, ...], ...], ...] = ()
    words: tuple[PdfWordToken, ...] = ()
    image_count: int = 0
    char_count: int = 0


class PdfDocumentContent(BaseModel):
    """Validated multipage PDF text representation passed downstream (untrusted input)."""

    model_config = ConfigDict(frozen=True)

    file_sha256: str
    page_count: int = Field(ge=1)
    pages: tuple[PdfPageContent, ...]
    validation: PdfValidationResult


class EvidenceField(BaseModel):
    """LLM wire field carrying raw extracted string plus required PDF page/quote evidence."""

    model_config = ConfigDict(extra="forbid")

    value: Optional[str] = None
    page_number: Optional[int] = Field(default=None, ge=1)
    supporting_quote: Optional[str] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class RawExtractedLine(BaseModel):
    """LLM wire representation of a single extracted invoice line item or charge/round-off."""

    model_config = ConfigDict(extra="forbid")

    line_no: int = Field(ge=1)
    line_type: LineType = "ITEM"
    item_code: EvidenceField = Field(default_factory=EvidenceField)
    description: EvidenceField = Field(default_factory=EvidenceField)
    hsn_code: EvidenceField = Field(default_factory=EvidenceField)
    quantity: EvidenceField = Field(default_factory=EvidenceField)
    unit_price: EvidenceField = Field(default_factory=EvidenceField)
    discount_amount: EvidenceField = Field(default_factory=EvidenceField)
    taxable_amount: EvidenceField = Field(default_factory=EvidenceField)
    gst_rate: EvidenceField = Field(default_factory=EvidenceField)
    cgst_amount: EvidenceField = Field(default_factory=EvidenceField)
    sgst_amount: EvidenceField = Field(default_factory=EvidenceField)
    igst_amount: EvidenceField = Field(default_factory=EvidenceField)
    tax_amount: EvidenceField = Field(default_factory=EvidenceField)
    line_total: EvidenceField = Field(default_factory=EvidenceField)
    is_explicit_round_off_label: bool = False
    row_page_number: Optional[int] = Field(default=None, ge=1)
    row_quote: Optional[str] = None


class RawInvoiceExtractionPayload(BaseModel):
    """Strict Pydantic schema enforced on structured LLM JSON output."""

    model_config = ConfigDict(extra="forbid")

    supplier_name: EvidenceField = Field(default_factory=EvidenceField)
    supplier_gstin: EvidenceField = Field(default_factory=EvidenceField)
    buyer_name: EvidenceField = Field(default_factory=EvidenceField)
    buyer_gstin: EvidenceField = Field(default_factory=EvidenceField)
    invoice_number: EvidenceField = Field(default_factory=EvidenceField)
    invoice_date: EvidenceField = Field(default_factory=EvidenceField)
    supply_date: EvidenceField = Field(default_factory=EvidenceField)
    po_reference: EvidenceField = Field(default_factory=EvidenceField)
    place_of_supply: EvidenceField = Field(default_factory=EvidenceField)
    currency: EvidenceField = Field(default_factory=EvidenceField)
    tax_type: EvidenceField = Field(default_factory=EvidenceField)
    subtotal: EvidenceField = Field(default_factory=EvidenceField)
    taxable_value: EvidenceField = Field(default_factory=EvidenceField)
    cgst_amount: EvidenceField = Field(default_factory=EvidenceField)
    sgst_amount: EvidenceField = Field(default_factory=EvidenceField)
    igst_amount: EvidenceField = Field(default_factory=EvidenceField)
    round_off_amount: EvidenceField = Field(default_factory=EvidenceField)
    grand_total: EvidenceField = Field(default_factory=EvidenceField)
    lines: list[RawExtractedLine] = Field(default_factory=list)
    extraction_notes: Optional[str] = None


class RawExtractionEnvelope(BaseModel):
    """Result envelope returned by BaseExtractor implementations."""

    model_config = ConfigDict(frozen=True)

    succeeded: bool
    provider: str
    model_name: str
    prompt_version: str = PROMPT_VERSION
    payload: Optional[RawInvoiceExtractionPayload] = None
    raw_response_json: Optional[dict] = None
    retry_count: int = 0
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    latency_ms: int = 0
    failure_category: ExtractionFailureCategory = "NONE"
    error_message: Optional[str] = None


class ValidatedLineItem(BaseModel):
    """Deterministic Decimal-validated invoice line after parsing raw LLM output."""

    model_config = ConfigDict(frozen=True)

    line_no: int
    line_type: LineType
    item_code: Optional[str] = None
    item_name: str
    hsn_code: Optional[str] = None
    qty: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    gst_rate: Optional[Decimal] = None
    taxable_amount: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    line_total: Optional[Decimal] = None
    is_explicit_round_off_label: bool = False
    parse_errors: tuple[str, ...] = ()


class ValidatedInvoiceHeader(BaseModel):
    """Deterministic Python-parsed header preserving raw strings and normalized values."""

    model_config = ConfigDict(frozen=True)

    supplier_name_raw: Optional[str] = None
    supplier_gstin_raw: Optional[str] = None
    buyer_name_raw: Optional[str] = None
    buyer_gstin_raw: Optional[str] = None
    invoice_number_raw: Optional[str] = None
    normalized_invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    invoice_date_raw: Optional[str] = None
    supply_date: Optional[date] = None
    po_ref_raw: Optional[str] = None
    place_of_supply: Optional[str] = None
    currency_raw: Optional[str] = None
    currency_normalized: Optional[str] = None
    tax_type: TaxType = "UNKNOWN"
    subtotal: Optional[Decimal] = None
    taxable_value: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None
    round_off_amount: Optional[Decimal] = None
    grand_total: Optional[Decimal] = None
    parse_errors: tuple[str, ...] = ()


class FieldGroundingRecord(BaseModel):
    """Deterministic verification outcome for a single extracted field or row."""

    model_config = ConfigDict(frozen=True)

    field_path: str
    extracted_value: Optional[str] = None
    page_number: Optional[int] = None
    supporting_quote: Optional[str] = None
    grounding_status: GroundingState
    label_proximity_passed: Optional[bool] = None
    confidence_score: Optional[Decimal] = None
    failure_reason: Optional[str] = None
    is_critical: bool = True


class GroundingEvaluation(BaseModel):
    """Aggregate grounding verification result across all header and line fields."""

    model_config = ConfigDict(frozen=True)

    records: tuple[FieldGroundingRecord, ...]
    field_statuses: dict[str, GroundingState]
    has_ungrounded_critical_fields: bool
    needs_review_reasons: tuple[str, ...] = ()
    verified_count: int = 0
    failed_count: int = 0
    missing_count: int = 0


class Stage4PipelineResult(BaseModel):
    """End-to-end Stage 4 outcome ready for persistence and Stage 3 matching handoff."""

    model_config = ConfigDict(frozen=True)

    file_sha256: str
    pdf_validation: PdfValidationResult
    extraction_succeeded: bool
    recommended_status: Literal["Extraction Failed", "Needs Review", "Extracted"]
    failure_category: ExtractionFailureCategory = "NONE"
    error_message: Optional[str] = None
    envelope: Optional[RawExtractionEnvelope] = None
    validated_header: Optional[ValidatedInvoiceHeader] = None
    validated_lines: tuple[ValidatedLineItem, ...] = ()
    grounding: Optional[GroundingEvaluation] = None
    review_reasons: tuple[str, ...] = ()
    is_preliminary: bool = True
