"""Deterministic duplicate detection: SHA-256, confirmed business key, and 7-day warning."""

from __future__ import annotations

from typing import Optional

from app.core.decimal_utils import normalize_invoice_number, quantize_currency
from app.matching.contracts import (
    ExistingInvoiceSnapshot,
    InvoiceMatchInput,
    MatchingFindingResult,
    ToleranceConfig,
    VendorSnapshot,
)

EXCLUDED_FROM_BUSINESS_REGISTRY = frozenset({"Extraction Failed", "Duplicate"})


def safe_normalize_invoice_number(raw: Optional[str]) -> Optional[str]:
    """Normalize invoice number or return None if missing/blank."""
    if raw is None or not raw.strip():
        return None
    try:
        return normalize_invoice_number(raw)
    except ValueError:
        return None


def detect_duplicates(
    *,
    invoice: InvoiceMatchInput,
    vendor: Optional[VendorSnapshot],
    existing_invoices: tuple[ExistingInvoiceSnapshot, ...],
    config: ToleranceConfig,
) -> tuple[Optional[str], list[MatchingFindingResult]]:
    """Run SHA-256, confirmed (vendor + normalized invoice no), and 7-calendar-day possible duplicate checks.

    Rejected invoices remain registered and participate in confirmed duplicate detection.
    """
    findings: list[MatchingFindingResult] = []
    norm_no = safe_normalize_invoice_number(invoice.invoice_number_raw)

    # 1. Exact SHA-256 duplicate (excluding prior Extraction Failed attempts, which may be reprocessed)
    if invoice.file_sha256:
        for existing in existing_invoices:
            if invoice.invoice_id is not None and existing.id == invoice.invoice_id:
                continue
            if (
                existing.file_sha256
                and existing.file_sha256.lower() == invoice.file_sha256.lower()
                and existing.status != "Extraction Failed"
            ):
                findings.append(
                    MatchingFindingResult(
                        finding_code="CONFIRMED_DUPLICATE",
                        severity="Blocker",
                        is_overridable=False,
                        related_invoice_id=existing.id,
                        expected_value="Unique uploaded document SHA-256",
                        actual_value=invoice.file_sha256,
                        amount_impact=invoice.grand_total,
                        explanation=(
                            f"Exact file SHA-256 duplicate of existing invoice #{existing.id} "
                            f"({existing.invoice_number_raw or 'unknown'}, status {existing.status})."
                        ),
                    )
                )
                return norm_no, findings

    # Without an identified vendor, vendor-scoped duplicate comparisons cannot match yet.
    if vendor is None:
        return norm_no, findings

    vendor_candidates = [
        ex
        for ex in existing_invoices
        if ex.vendor_id == vendor.id
        and (invoice.invoice_id is None or ex.id != invoice.invoice_id)
        and ex.status not in EXCLUDED_FROM_BUSINESS_REGISTRY
    ]

    # 2. Confirmed business duplicate: same vendor + normalized invoice number (Rejected remains registered!)
    if norm_no is not None:
        for existing in vendor_candidates:
            existing_norm = existing.normalized_invoice_number or safe_normalize_invoice_number(
                existing.invoice_number_raw
            )
            if existing_norm == norm_no:
                findings.append(
                    MatchingFindingResult(
                        finding_code="CONFIRMED_DUPLICATE",
                        severity="Blocker",
                        is_overridable=False,
                        related_invoice_id=existing.id,
                        expected_value="Unique normalized invoice number per supplier",
                        actual_value=norm_no,
                        amount_impact=invoice.grand_total,
                        explanation=(
                            f"Confirmed duplicate: vendor '{vendor.name}' already submitted normalized "
                            f"invoice '{norm_no}' on invoice #{existing.id} (status: {existing.status})."
                        ),
                    )
                )
                return norm_no, findings

    # 3. 7-calendar-day possible duplicate: same vendor, different normalized invoice number,
    #    identical quantized grand_total (including GST), within configured calendar days.
    if invoice.grand_total is None or invoice.invoice_date is None:
        if vendor_candidates:
            findings.append(
                MatchingFindingResult(
                    finding_code="POSSIBLE_DUPLICATE_AMBIGUOUS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    explanation=(
                        "Invoice date or grand total is missing; cannot complete 7-calendar-day "
                        "possible-duplicate comparison. Routed to Needs Review."
                    ),
                )
            )
        return norm_no, findings

    norm_total = quantize_currency(invoice.grand_total, allow_negative=True)
    for existing in vendor_candidates:
        existing_norm = existing.normalized_invoice_number or safe_normalize_invoice_number(
            existing.invoice_number_raw
        )
        if norm_no is not None and existing_norm == norm_no:
            continue
        if existing.grand_total is None or existing.invoice_date is None:
            findings.append(
                MatchingFindingResult(
                    finding_code="POSSIBLE_DUPLICATE_AMBIGUOUS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    related_invoice_id=existing.id,
                    explanation=(
                        f"Prior invoice #{existing.id} for vendor '{vendor.name}' lacks date or grand total "
                        "for 7-calendar-day possible-duplicate verification; routed to Needs Review."
                    ),
                )
            )
            continue

        existing_total = quantize_currency(existing.grand_total, allow_negative=True)
        day_diff = abs((invoice.invoice_date - existing.invoice_date).days)
        if existing_total == norm_total and day_diff <= config.possible_duplicate_days:
            findings.append(
                MatchingFindingResult(
                    finding_code="POSSIBLE_DUPLICATE",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    related_invoice_id=existing.id,
                    expected_value=f"> {config.possible_duplicate_days} calendar days or distinct total",
                    actual_value=f"{norm_total:.2f} within {day_diff} day(s) of {existing.invoice_number_raw}",
                    amount_impact=norm_total,
                    explanation=(
                        f"Possible duplicate warning: invoice total {norm_total:.2f} matches vendor "
                        f"invoice #{existing.id} ({existing.invoice_number_raw}) dated {existing.invoice_date} "
                        f"({day_diff} calendar day(s) apart)."
                    ),
                )
            )
            break

    return norm_no, findings
