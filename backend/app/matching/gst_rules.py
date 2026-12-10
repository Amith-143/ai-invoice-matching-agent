"""Deterministic Indian GSTIN checksum, Place-of-Supply, and effective-date HSN rules."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
from typing import Optional

from app.core.decimal_utils import FinancialValueError, compute_gst_amount, quantize_currency
from app.matching.contracts import (
    BuyerContext,
    HsnRateSnapshot,
    InvoiceLineInput,
    InvoiceMatchInput,
    MatchingFindingResult,
    PoLineSnapshot,
    PurchaseOrderSnapshot,
    VendorSnapshot,
)

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_FORMAT_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAREN_STATE_CODE_RE = re.compile(r"\(\s*([0-9]{2})\s*\)")
TRAILING_STATE_CODE_RE = re.compile(r"(?:^|[\s,\-–:/])([0-9]{2})\s*$")

INDIAN_STATE_CODES: dict[str, str] = {
    "jammu and kashmir": "01",
    "himachal pradesh": "02",
    "punjab": "03",
    "chandigarh": "04",
    "uttarakhand": "05",
    "haryana": "06",
    "delhi": "07",
    "rajasthan": "08",
    "uttar pradesh": "09",
    "bihar": "10",
    "sikkim": "11",
    "arunachal pradesh": "12",
    "nagaland": "13",
    "manipur": "14",
    "mizoram": "15",
    "tripura": "16",
    "meghalaya": "17",
    "assam": "18",
    "west bengal": "19",
    "jharkhand": "20",
    "odisha": "21",
    "chhattisgarh": "22",
    "madhya pradesh": "23",
    "gujarat": "24",
    "daman and diu": "25",
    "dadra and nagar haveli and daman and diu": "26",
    "maharashtra": "27",
    "karnataka": "29",
    "goa": "30",
    "lakshadweep": "31",
    "kerala": "32",
    "tamil nadu": "33",
    "puducherry": "34",
    "andaman and nicobar islands": "35",
    "telangana": "36",
    "andhra pradesh": "37",
    "ladakh": "38",
    "other territory": "97",
}

VALID_GST_STATE_CODES: frozenset[str] = frozenset(INDIAN_STATE_CODES.values()) | {"25", "97"}
_STATE_NAMES_BY_LENGTH = tuple(sorted(INDIAN_STATE_CODES.keys(), key=len, reverse=True))


def compute_gstin_checksum_char(prefix_14: str) -> str:
    """Compute Indian GSTIN 15th mod-36 check character."""
    total = 0
    for idx, ch in enumerate(prefix_14):
        product = GSTIN_CHARS.index(ch) * (1 if idx % 2 == 0 else 2)
        total += product // 36 + product % 36
    return GSTIN_CHARS[(36 - total % 36) % 36]


def validate_gstin_format_and_checksum(gstin: Optional[str]) -> tuple[bool, str]:
    """Validate GSTIN syntax and mod-36 checksum.

    Note: A valid checksum NEVER proves that a GSTIN registration is currently active.
    """
    if not gstin or not gstin.strip():
        return False, "GSTIN is missing."
    cleaned = gstin.strip().upper()
    if len(cleaned) != 15:
        return False, f"GSTIN '{cleaned}' length is {len(cleaned)}, expected 15."
    if not GSTIN_FORMAT_RE.fullmatch(cleaned):
        return False, f"GSTIN '{cleaned}' fails format specification."
    expected = compute_gstin_checksum_char(cleaned[:14])
    if cleaned[14] != expected:
        return False, f"GSTIN '{cleaned}' fails mod-36 checksum (expected check char '{expected}', got '{cleaned[14]}')."
    return True, "Valid format and checksum (active registration not verified)."


def parse_place_of_supply_code(value: Optional[str]) -> tuple[Optional[str], bool]:
    """Parse Place of Supply state/UT code without misreading street or PIN numbers.

    Precedence:
    1. Exact 2-digit valid GST state/UT code (e.g. '36', '25', '97').
    2. Explicit parenthesized code '(DD)' and/or trailing state code.
    3. Recognized Indian state/UT name matched as whole words.
    Returns (state_code, has_conflict). Conflicting or unresolved inputs yield (None, ...).
    """
    if not value or not value.strip():
        return None, False
    raw = value.strip()
    if raw.isdigit():
        return (raw, False) if len(raw) == 2 and raw in VALID_GST_STATE_CODES else (None, False)

    explicit_codes: list[str] = []
    for m in PAREN_STATE_CODE_RE.finditer(raw):
        code = m.group(1)
        if code in VALID_GST_STATE_CODES:
            explicit_codes.append(code)
    trailing = TRAILING_STATE_CODE_RE.search(raw)
    if trailing:
        t_code = trailing.group(1)
        if t_code in VALID_GST_STATE_CODES:
            explicit_codes.append(t_code)

    cleaned_alpha = re.sub(r"[^a-z\s]", " ", raw.lower())
    cleaned_alpha = re.sub(r"\s+", " ", cleaned_alpha).strip()
    matched_name_codes: list[str] = []
    for name in _STATE_NAMES_BY_LENGTH:
        if re.search(rf"\b{re.escape(name)}\b", cleaned_alpha):
            matched_name_codes.append(INDIAN_STATE_CODES[name])
            break

    all_candidates = set(explicit_codes) | set(matched_name_codes)
    if len(all_candidates) > 1:
        return None, True
    if len(all_candidates) == 1:
        return next(iter(all_candidates)), False
    return None, False


def parse_state_code(value: Optional[str]) -> Optional[str]:
    """Extract unambiguous supported two-digit GST state/UT code or None."""
    code, has_conflict = parse_place_of_supply_code(value)
    return None if has_conflict else code


def resolve_time_of_supply_date(
    *,
    invoice_date: Optional[date],
    supply_date: Optional[date] = None,
    payment_date: Optional[date] = None,
) -> tuple[Optional[date], bool, str]:
    """Determine GST time-of-supply date (Section 12 goods baseline: earliest of invoice/payment date).

    Returns (effective_date, is_ambiguous, note). Missing critical dates route to Needs Review.
    """
    if invoice_date is None and payment_date is None:
        return None, True, "Invoice date and payment date are missing; cannot apply HSN effective-date lookup."
    candidates = [d for d in (invoice_date, payment_date) if d is not None]
    tax_point = min(candidates)
    if supply_date is not None and invoice_date is not None and supply_date < invoice_date:
        # Retention/removal earlier than invoice date can indicate delayed invoicing under Sec 12(2);
        # keep invoice/payment date as tax point unless rate window changed between dates (checked below).
        return tax_point, False, f"Time-of-supply date {tax_point.isoformat()} (earliest of invoice/payment date)."
    return tax_point, False, f"Time-of-supply date {tax_point.isoformat()}."


def lookup_effective_hsn_rate(
    hsn_code: str,
    effective_date: date,
    hsn_rates: tuple[HsnRateSnapshot, ...],
) -> tuple[Optional[HsnRateSnapshot], bool]:
    """Find active HSN rate record on effective_date. Returns (rate_row, has_ambiguous_overlap)."""
    code = hsn_code.strip()
    matches = [
        r
        for r in hsn_rates
        if r.hsn_code.strip() == code
        and r.effective_from <= effective_date
        and (r.effective_to is None or effective_date <= r.effective_to)
    ]
    if len(matches) > 1:
        return None, True
    if len(matches) == 1:
        return matches[0], False
    return None, False


def validate_gst_and_hsn(
    *,
    invoice: InvoiceMatchInput,
    vendor: Optional[VendorSnapshot],
    po: Optional[PurchaseOrderSnapshot],
    buyer: BuyerContext,
    hsn_rates: tuple[HsnRateSnapshot, ...],
    matched_po_lines: dict[int, Optional[PoLineSnapshot]],
) -> list[MatchingFindingResult]:
    """Run all GSTIN, vendor-master, Place-of-Supply, and date-effective HSN checks."""
    findings: list[MatchingFindingResult] = []

    # 1. Supplier GSTIN format/checksum check
    sup_gstin_ok, sup_gstin_msg = validate_gstin_format_and_checksum(invoice.supplier_gstin_raw)
    if not sup_gstin_ok:
        findings.append(
            MatchingFindingResult(
                finding_code="INVALID_GSTIN",
                severity="Blocker",
                is_overridable=False,
                expected_value=vendor.gstin if vendor else "Valid 15-char GSTIN",
                actual_value=invoice.supplier_gstin_raw or "<missing>",
                explanation=f"Supplier GSTIN validation failed: {sup_gstin_msg}",
            )
        )

    # 2. Buyer GSTIN format/checksum check (or Needs Review when buyer master configures one)
    if invoice.buyer_gstin_raw is None or not invoice.buyer_gstin_raw.strip():
        if buyer.gstin:
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_TAX_FACTS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    expected_value=buyer.gstin,
                    actual_value="<missing>",
                    explanation=(
                        "Invoice buyer GSTIN is missing while buyer master has a configured GSTIN; "
                        "routed to Needs Review."
                    ),
                )
            )
    else:
        buy_ok, buy_msg = validate_gstin_format_and_checksum(invoice.buyer_gstin_raw)
        if not buy_ok:
            findings.append(
                MatchingFindingResult(
                    finding_code="INVALID_GSTIN",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=buyer.gstin or "Valid 15-char buyer GSTIN",
                    actual_value=invoice.buyer_gstin_raw,
                    explanation=f"Buyer GSTIN validation failed: {buy_msg}",
                )
            )
        elif buyer.gstin and invoice.buyer_gstin_raw.strip().upper() != buyer.gstin.strip().upper():
            findings.append(
                MatchingFindingResult(
                    finding_code="GST_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=buyer.gstin,
                    actual_value=invoice.buyer_gstin_raw.strip().upper(),
                    explanation="Invoice buyer GSTIN does not match buyer master GSTIN.",
                )
            )

    # 3. Vendor master GSTIN & state-code consistency
    if vendor is not None:
        vendor_gstin_clean = vendor.gstin.strip().upper()
        if invoice.supplier_gstin_raw:
            inv_sup_clean = invoice.supplier_gstin_raw.strip().upper()
            if inv_sup_clean != vendor_gstin_clean and sup_gstin_ok:
                findings.append(
                    MatchingFindingResult(
                        finding_code="INVALID_GSTIN",
                        severity="Blocker",
                        is_overridable=False,
                        expected_value=vendor_gstin_clean,
                        actual_value=inv_sup_clean,
                        explanation="Invoice supplier GSTIN does not match vendor master GSTIN.",
                    )
                )
            if sup_gstin_ok and inv_sup_clean[:2] != vendor.state_code.strip():
                findings.append(
                    MatchingFindingResult(
                        finding_code="INVALID_GSTIN",
                        severity="Blocker",
                        is_overridable=False,
                        expected_value=vendor.state_code,
                        actual_value=inv_sup_clean[:2],
                        explanation="Supplier GSTIN state prefix disagrees with vendor master state code.",
                    )
                )
        if vendor_gstin_clean[:2] != vendor.state_code.strip():
            findings.append(
                MatchingFindingResult(
                    finding_code="INVALID_GSTIN",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=vendor.state_code,
                    actual_value=vendor_gstin_clean[:2],
                    explanation="Vendor master GSTIN state prefix is inconsistent with vendor state code.",
                )
            )

    # 4. Place-of-Supply & GST Type (never infer IGST blindly from vendor vs buyer state code alone!)
    supplier_state = (
        vendor.state_code.strip()
        if vendor is not None
        else (invoice.supplier_gstin_raw.strip()[:2] if sup_gstin_ok and invoice.supplier_gstin_raw else None)
    )
    pos_code, pos_conflict = parse_place_of_supply_code(invoice.place_of_supply)

    if pos_conflict:
        findings.append(
            MatchingFindingResult(
                finding_code="AMBIGUOUS_TAX_FACTS",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                expected_value="Consistent Place of Supply state code and name",
                actual_value=invoice.place_of_supply or "<conflicting>",
                explanation="Place of Supply contains conflicting state name and code; routed to Needs Review.",
            )
        )
    elif pos_code is None and po is not None:
        # When explicit Place of Supply text is missing on the invoice, check bill-to/ship-to consistency:
        # only unambiguous when both match and no conflict exists; otherwise route to Needs Review.
        if po.bill_to_state_code != po.ship_to_state_code:
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_TAX_FACTS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    expected_value="Explicit Place of Supply",
                    actual_value=f"bill_to={po.bill_to_state_code}, ship_to={po.ship_to_state_code}",
                    explanation=(
                        "PO bill-to and ship-to state codes differ and invoice Place of Supply is missing; "
                        "cannot determine IGST vs CGST+SGST safely without Reviewer verification."
                    ),
                )
            )
        else:
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_TAX_FACTS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    expected_value="Explicit Place of Supply on invoice",
                    actual_value="<missing>",
                    explanation=(
                        "Invoice Place of Supply is missing; GST treatment requires human verification rather than assuming state-code match."
                    ),
                )
            )
    elif pos_code is None:
        findings.append(
            MatchingFindingResult(
                finding_code="AMBIGUOUS_TAX_FACTS",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                expected_value="Valid Place of Supply",
                actual_value=invoice.place_of_supply or "<missing>",
                explanation="Place of Supply is missing or unparseable; routed to Needs Review.",
            )
        )
    elif supplier_state is None:
        findings.append(
            MatchingFindingResult(
                finding_code="AMBIGUOUS_TAX_FACTS",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                explanation="Supplier origin state is unavailable; cannot confirm CGST+SGST vs IGST.",
            )
        )
    else:
        expected_tax_type = "CGST+SGST" if pos_code == supplier_state else "IGST"
        if invoice.tax_type in (None, "UNKNOWN", "MIXED"):
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_TAX_FACTS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    expected_value=expected_tax_type,
                    actual_value=str(invoice.tax_type or "<missing>"),
                    explanation="Invoice tax type is MIXED, UNKNOWN, or missing; routed to Needs Review.",
                )
            )
        elif invoice.tax_type != expected_tax_type:
            findings.append(
                MatchingFindingResult(
                    finding_code="GST_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=expected_tax_type,
                    actual_value=invoice.tax_type,
                    explanation=(
                        f"Wrong GST type: supplier state {supplier_state} and Place of Supply {pos_code} "
                        f"require {expected_tax_type}, but invoice charged {invoice.tax_type}."
                    ),
                )
            )

    # 5. Time-of-Supply HSN rate lookup per ITEM line
    tax_point, date_ambiguous, date_note = resolve_time_of_supply_date(
        invoice_date=invoice.invoice_date,
        supply_date=invoice.supply_date,
        payment_date=invoice.payment_date,
    )
    if date_ambiguous or tax_point is None:
        findings.append(
            MatchingFindingResult(
                finding_code="AMBIGUOUS_TAX_FACTS",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                explanation=date_note,
            )
        )
        return findings

    for line in invoice.lines:
        if line.line_type != "ITEM":
            continue
        hsn = (line.hsn_code or "").strip()
        if not hsn:
            findings.append(
                MatchingFindingResult(
                    finding_code="HSN_MISSING",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    actual_value="<missing HSN>",
                    explanation=f"Line {line.line_no} is missing an HSN code; routed to Needs Review.",
                )
            )
            continue

        rate_row, overlap = lookup_effective_hsn_rate(hsn, tax_point, hsn_rates)
        if overlap:
            findings.append(
                MatchingFindingResult(
                    finding_code="AMBIGUOUS_TAX_FACTS",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=True,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    actual_value=hsn,
                    explanation=f"Multiple overlapping HSN master rate rows exist for HSN '{hsn}' on {tax_point}.",
                )
            )
            continue

        # Check whether supply_date vs invoice_date spans an HSN rate transition
        if invoice.supply_date is not None and invoice.supply_date != tax_point and rate_row is not None:
            alt_row, _ = lookup_effective_hsn_rate(hsn, invoice.supply_date, hsn_rates)
            if alt_row is not None and alt_row.gst_rate != rate_row.gst_rate:
                findings.append(
                    MatchingFindingResult(
                        finding_code="AMBIGUOUS_TAX_FACTS",
                        severity="Warning",
                        is_overridable=False,
                        requires_needs_review=True,
                        line_no=line.line_no,
                        invoice_line_id=line.db_line_id,
                        expected_value=f"{rate_row.gst_rate:.2f}% / {alt_row.gst_rate:.2f}%",
                        actual_value=f"{line.gst_rate:.2f}%",
                        explanation=(
                            f"HSN '{hsn}' rate changed between supply date ({invoice.supply_date}) and "
                            f"invoice date ({tax_point}); time-of-supply verification required."
                        ),
                    )
                )
                continue

        if rate_row is None:
            needs_review_missing_hsn = line.gst_rate is None or invoice.tax_type in (None, "UNKNOWN", "MIXED")
            findings.append(
                MatchingFindingResult(
                    finding_code="HSN_MISSING",
                    severity="Warning",
                    is_overridable=False,
                    requires_needs_review=needs_review_missing_hsn,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    expected_value="HSN entry in rate master",
                    actual_value=hsn,
                    explanation=f"HSN '{hsn}' on line {line.line_no} is absent from HSN rate master as of {tax_point}.",
                )
            )
            continue

        if line.gst_rate != rate_row.gst_rate:
            po_line = matched_po_lines.get(line.line_no)
            impact: Optional[Decimal] = None
            try:
                tax_base = quantize_currency(
                    line.taxable_amount, field_name="line_taxable", allow_negative=False
                )
                expected_tax = compute_gst_amount(tax_base, rate_row.gst_rate)
                actual_tax = compute_gst_amount(tax_base, line.gst_rate)
                impact = quantize_currency(actual_tax - expected_tax, allow_negative=True)
            except FinancialValueError as exc:
                findings.append(
                    MatchingFindingResult(
                        finding_code="ARITHMETIC_MISMATCH",
                        severity="Blocker",
                        is_overridable=False,
                        line_no=line.line_no,
                        invoice_line_id=line.db_line_id,
                        actual_value=f"taxable_amount={line.taxable_amount}, gst_rate={line.gst_rate}",
                        explanation=(
                            f"Line {line.line_no} contains invalid financial value for GST calculation: {exc}"
                        ),
                    )
                )

            actual_rate_str = (
                f"{line.gst_rate:.2f}%" if line.gst_rate.is_finite() else str(line.gst_rate)
            )
            findings.append(
                MatchingFindingResult(
                    finding_code="GST_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    po_line_id=po_line.id if po_line else None,
                    expected_value=f"{rate_row.gst_rate:.2f}%",
                    actual_value=actual_rate_str,
                    amount_impact=impact,
                    explanation=(
                        f"Line {line.line_no} ('{line.item_name}', HSN {hsn}) billed GST rate "
                        f"{actual_rate_str} instead of master rate {rate_row.gst_rate:.2f}% "
                        f"(effective {rate_row.effective_from})."
                    ),
                )
            )

    return findings
