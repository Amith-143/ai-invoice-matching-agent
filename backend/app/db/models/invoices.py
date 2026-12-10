"""Invoice, uploaded document, extraction evidence, matching, correction, and override ORM models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CHAR,
    Computed,
    Date,
    DECIMAL,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now

INVOICE_STATUS_ENUM = (
    "Uploaded",
    "Extracting",
    "Extraction Failed",
    "Duplicate",
    "Needs Review",
    "Flagged",
    "Matched",
    "Approved",
    "Rejected",
)
TAX_TYPE_ENUM = ("CGST+SGST", "IGST", "MIXED", "UNKNOWN")
LINE_TYPE_ENUM = ("ITEM", "ROUND_OFF", "ADDITIONAL_CHARGE")
EXTRACTION_STATUS_ENUM = ("Succeeded", "Failed")
GROUNDING_STATUS_ENUM = ("Verified", "Failed", "Missing", "HumanConfirmed")
TRIGGER_TYPE_ENUM = ("Initial", "HumanCorrection", "MasterDataUpdate", "Reprocess")
MATCHING_RESULT_STATUS_ENUM = ("Duplicate", "Needs Review", "Flagged", "Matched")
SEVERITY_ENUM = ("Blocker", "Warning", "Info")
OVERRIDE_ORIG_SEVERITY_ENUM = ("Blocker",)


class UploadedDocument(Base):
    __tablename__ = "uploaded_documents"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    file_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BIGINT(unsigned=True), nullable=False)
    page_count: Mapped[Optional[int]] = mapped_column(INTEGER(unsigned=True), nullable=True)
    uploaded_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=False
    )
    uploaded_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    invoices: Mapped[list["Invoice"]] = relationship(back_populates="document")

    __table_args__ = (
        UniqueConstraint("file_sha256", name="uq_uploaded_documents_file_sha256"),
        UniqueConstraint("storage_path", name="uq_uploaded_documents_storage_path"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("uploaded_documents.id"), nullable=False
    )
    uploaded_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=False
    )
    vendor_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("vendors.id"), nullable=True
    )
    po_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("purchase_orders.id"), nullable=True
    )
    invoice_number_raw: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    normalized_invoice_number: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    canonical_registry_key: Mapped[Optional[str]] = mapped_column(
        String(120),
        Computed(
            "CASE WHEN vendor_id IS NULL OR normalized_invoice_number IS NULL "
            "OR status IN ('Extraction Failed', 'Duplicate') THEN NULL "
            "ELSE CONCAT(vendor_id, ':', normalized_invoice_number) END",
            persisted=True,
        ),
        nullable=True,
    )
    invoice_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    po_ref_raw: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    supplier_gstin_raw: Mapped[Optional[str]] = mapped_column(CHAR(15), nullable=True)
    buyer_gstin_raw: Mapped[Optional[str]] = mapped_column(CHAR(15), nullable=True)
    place_of_supply: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tax_type: Mapped[Optional[str]] = mapped_column(
        Enum(*TAX_TYPE_ENUM, name="tax_type_enum"), nullable=True
    )
    taxable_value: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    cgst_amount: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    sgst_amount: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    igst_amount: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    round_off_amount: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    grand_total: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(*INVOICE_STATUS_ENUM, name="invoice_status_enum"),
        nullable=False,
        default="Uploaded",
    )
    is_preliminary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    current_extraction_attempt_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "extraction_attempts.id",
            use_alter=True,
            name="fk_invoices_current_extraction_attempt",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    current_matching_run_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey(
            "matching_runs.id",
            use_alter=True,
            name="fk_invoices_current_matching_run",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    approved_by: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    rejected_by: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=True
    )
    rejected_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )

    document: Mapped["UploadedDocument"] = relationship(back_populates="invoices")
    lines: Mapped[list["InvoiceLine"]] = relationship(back_populates="invoice")
    extraction_attempts: Mapped[list["ExtractionAttempt"]] = relationship(
        back_populates="invoice", foreign_keys="ExtractionAttempt.invoice_id"
    )
    matching_runs: Mapped[list["MatchingRun"]] = relationship(
        back_populates="invoice", foreign_keys="MatchingRun.invoice_id"
    )

    __table_args__ = (
        UniqueConstraint("canonical_registry_key", name="uq_invoices_canonical_registry_key"),
        Index("ix_invoices_possible_duplicate", "vendor_id", "grand_total", "invoice_date"),
        Index("ix_invoices_status", "status"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class ExtractionAttempt(Base):
    __tablename__ = "extraction_attempts"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*EXTRACTION_STATUS_ENUM, name="extraction_status_enum"), nullable=False
    )
    retry_count: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False, default=0)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(INTEGER(unsigned=True), nullable=True)
    completion_tokens: Mapped[Optional[int]] = mapped_column(INTEGER(unsigned=True), nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(INTEGER(unsigned=True), nullable=True)
    raw_response_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    invoice: Mapped["Invoice"] = relationship(
        back_populates="extraction_attempts", foreign_keys=[invoice_id]
    )

    __table_args__ = (
        UniqueConstraint("invoice_id", "attempt_no", name="uq_extraction_attempts_inv_attempt"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    extraction_attempt_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("extraction_attempts.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    line_no: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    line_type: Mapped[str] = mapped_column(
        Enum(*LINE_TYPE_ENUM, name="line_type_enum"), nullable=False, default="ITEM"
    )
    item_code: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    item_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hsn_code: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    qty: Mapped[Decimal] = mapped_column(DECIMAL(14, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(DECIMAL(14, 4), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(DECIMAL(5, 2), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(DECIMAL(14, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(DECIMAL(14, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(DECIMAL(14, 2), nullable=False)
    matched_po_line_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("po_lines.id", ondelete="SET NULL"), nullable=True
    )
    match_confidence: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(5, 2), nullable=True)
    is_human_corrected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    invoice: Mapped["Invoice"] = relationship(back_populates="lines")

    __table_args__ = (
        Index("ix_invoice_lines_invoice_active", "invoice_id", "is_active"),
        Index("ix_invoice_lines_matched_po_line", "matched_po_line_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class ExtractionFieldEvidence(Base):
    __tablename__ = "extraction_field_evidence"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    extraction_attempt_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("extraction_attempts.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    field_path: Mapped[str] = mapped_column(String(120), nullable=False)
    extracted_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_number: Mapped[Optional[int]] = mapped_column(INTEGER(unsigned=True), nullable=True)
    supporting_quote: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    grounding_status: Mapped[str] = mapped_column(
        Enum(*GROUNDING_STATUS_ENUM, name="grounding_status_enum"), nullable=False
    )
    label_proximity_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    confidence_score: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(5, 4), nullable=True)
    is_human_corrected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    corrected_from_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verified_by: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=True
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(DATETIME(fsp=6), nullable=True)

    __table_args__ = (
        Index("ix_extraction_field_evidence_inv_attempt", "invoice_id", "extraction_attempt_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class MatchingRun(Base):
    __tablename__ = "matching_runs"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    extraction_attempt_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("extraction_attempts.id"), nullable=True
    )
    triggered_by: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=True
    )
    trigger_type: Mapped[str] = mapped_column(
        Enum(*TRIGGER_TYPE_ENUM, name="trigger_type_enum"), nullable=False
    )
    is_preliminary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resulting_status: Mapped[str] = mapped_column(
        Enum(*MATCHING_RESULT_STATUS_ENUM, name="matching_result_status_enum"), nullable=False
    )
    rules_version: Mapped[str] = mapped_column(String(40), nullable=False)
    config_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    invoice: Mapped["Invoice"] = relationship(
        back_populates="matching_runs", foreign_keys=[invoice_id]
    )
    findings: Mapped[list["MatchingFinding"]] = relationship(back_populates="matching_run")

    __table_args__ = (
        UniqueConstraint("invoice_id", "version_no", name="uq_matching_runs_inv_version"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class MatchingFinding(Base):
    __tablename__ = "matching_findings"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    matching_run_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("matching_runs.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    invoice_line_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoice_lines.id", ondelete="SET NULL"), nullable=True
    )
    finding_code: Mapped[str] = mapped_column(String(50), nullable=False)
    severity: Mapped[str] = mapped_column(Enum(*SEVERITY_ENUM, name="finding_severity_enum"), nullable=False)
    is_overridable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expected_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    actual_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    amount_impact: Mapped[Optional[Decimal]] = mapped_column(DECIMAL(14, 2), nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    related_invoice_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    matching_run: Mapped["MatchingRun"] = relationship(back_populates="findings")

    __table_args__ = (
        Index("ix_matching_findings_run_id", "matching_run_id"),
        Index("ix_matching_findings_inv_severity", "invoice_id", "severity"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class FieldCorrection(Base):
    __tablename__ = "field_corrections"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    field_path: Mapped[str] = mapped_column(String(120), nullable=False)
    previous_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    previous_attempt_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("extraction_attempts.id"), nullable=True
    )
    corrected_by: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=False
    )
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    __table_args__ = (
        Index("ix_field_corrections_inv_created", "invoice_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class BlockerOverride(Base):
    __tablename__ = "blocker_overrides"

    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    matching_finding_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("matching_findings.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id"), nullable=False
    )
    original_severity: Mapped[str] = mapped_column(
        Enum(*OVERRIDE_ORIG_SEVERITY_ENUM, name="override_orig_severity_enum"), nullable=False
    )
    overridden_status: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_note: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_document_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    __table_args__ = (
        UniqueConstraint("matching_finding_id", name="uq_blocker_overrides_finding"),
        Index("ix_blocker_overrides_invoice_id", "invoice_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )
