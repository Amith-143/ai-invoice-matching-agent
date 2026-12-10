"""Deterministic 5-step Decimal financial calculations and tolerance helpers."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, localcontext
import re
from typing import Optional

from app.core.decimal_utils import (
    CURRENCY_QUANTUM,
    INTERMEDIATE_PRECISION,
    FinancialValueError,
    compute_gst_amount,
    compute_line_amount,
    quantize_currency,
    quantize_qty_or_price,
)
from app.matching.contracts import (
    FinancialSummaryResult,
    InvoiceLineInput,
    InvoiceMatchInput,
    MatchingFindingResult,
    ToleranceConfig,
)

ROUND_OFF_LABEL_RE = re.compile(
    r"^(round\s*[-]?\s*off|rounding(\s+adjustment)?)$",
    re.IGNORECASE,
)


def is_explicit_round_off_label(label: str) -> bool:
    """Return True only for an explicitly labelled Round Off / Rounding Adjustment description."""
    return bool(ROUND_OFF_LABEL_RE.fullmatch(label.strip())) if label else False


def _safe_impact(diff: Decimal) -> Optional[Decimal]:
    try:
        return quantize_currency(diff, field_name="amount_impact", allow_negative=True)
    except FinancialValueError:
        return None


def _safe_quantize_currency(
    value: Decimal,
    *,
    field_name: str,
    allow_negative: bool,
    findings: list[MatchingFindingResult],
    finding_code: str = "ARITHMETIC_MISMATCH",
    line_no: Optional[int] = None,
    invoice_line_id: Optional[int] = None,
) -> Optional[Decimal]:
    try:
        return quantize_currency(value, field_name=field_name, allow_negative=allow_negative)
    except FinancialValueError as exc:
        findings.append(
            MatchingFindingResult(
                finding_code=finding_code,
                severity="Blocker",
                is_overridable=False,
                line_no=line_no,
                invoice_line_id=invoice_line_id,
                actual_value=str(value),
                explanation=f"Invalid financial value in '{field_name}': {exc}",
            )
        )
        return None


def compute_unit_price_tolerance(po_unit_price: Decimal, config: ToleranceConfig) -> Decimal:
    """Compute approved unit price tolerance: max(1% of PO unit price, Rs. 0.50 floor)."""
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        pct_tol = (po_unit_price * config.price_tolerance_pct).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
    return max(pct_tol, config.price_tolerance_floor)


def compute_price_variance_impact(
    *,
    invoice_unit_price: Decimal,
    po_unit_price: Decimal,
    billed_qty: Decimal,
    gst_rate: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (base_impact, gst_impact, total_impact) rounded ROUND_HALF_UP to 2 d.p."""
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        unit_diff = invoice_unit_price - po_unit_price
        base = (unit_diff * billed_qty).quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)
        gst = (base * (gst_rate / Decimal("100"))).quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)
        total = (base + gst).quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)
    return base, gst, total


def run_five_step_financial_checks(
    invoice: InvoiceMatchInput,
    config: ToleranceConfig,
) -> tuple[Optional[FinancialSummaryResult], list[MatchingFindingResult]]:
    """Execute the approved 5-step Decimal financial validation sequence with zero double-counting.

    Sequence:
    1. Calculate expected line amounts (qty * unit_price -> 2 d.p. ROUND_HALF_UP).
    2. Validate per-line arithmetic within line_arithmetic_tolerance (Rs. 0.05).
    3. Calculate taxable totals and applicable GST.
    4. Validate at most one explicitly labelled Round Off / Rounding Adjustment (|adj| <= Rs. 1.00).
    5. Compare resulting payable total against extracted grand total within invoice_total_tolerance (Rs. 1.00).
    """
    findings: list[MatchingFindingResult] = []
    calc_taxable_sum = Decimal("0.00")
    calc_tax_sum = Decimal("0.00")
    round_off_lines: list[InvoiceLineInput] = []

    for line in invoice.lines:
        if line.line_type == "ROUND_OFF":
            round_off_lines.append(line)
            continue

        if line.line_type == "ADDITIONAL_CHARGE":
            # Additional charges must still be accounted for in invoice arithmetic if included on bill,
            # while charge authorization is checked separately in the matching orchestrator.
            try:
                charge_amt = quantize_currency(line.taxable_amount, field_name="charge_taxable", allow_negative=False)
                charge_tax = quantize_currency(line.tax_amount, field_name="charge_tax", allow_negative=False)
                actual_charge_total = quantize_currency(line.line_total, field_name="charge_line_total", allow_negative=False)
            except FinancialValueError as exc:
                findings.append(
                    MatchingFindingResult(
                        finding_code="ARITHMETIC_MISMATCH",
                        severity="Blocker",
                        is_overridable=False,
                        line_no=line.line_no,
                        invoice_line_id=line.db_line_id,
                        actual_value=str(line.line_total),
                        explanation=f"Additional charge line {line.line_no} contains invalid financial value: {exc}",
                    )
                )
                continue

            expected_charge_total = quantize_currency(charge_amt + charge_tax, allow_negative=False)
            if abs(actual_charge_total - expected_charge_total) > config.line_arithmetic_tolerance:
                findings.append(
                    MatchingFindingResult(
                        finding_code="ARITHMETIC_MISMATCH",
                        severity="Blocker",
                        is_overridable=False,
                        line_no=line.line_no,
                        invoice_line_id=line.db_line_id,
                        expected_value=f"{expected_charge_total:.2f}",
                        actual_value=f"{actual_charge_total:.2f}",
                        tolerance_value=f"{config.line_arithmetic_tolerance:.2f}",
                        amount_impact=quantize_currency(actual_charge_total - expected_charge_total, allow_negative=True),
                        explanation=(
                            f"Additional charge line {line.line_no} total {actual_charge_total:.2f} differs from "
                            f"{charge_amt:.2f} + {charge_tax:.2f} = {expected_charge_total:.2f}, "
                            f"exceeding line tolerance Rs. {config.line_arithmetic_tolerance:.2f}."
                        ),
                    )
                )
            calc_taxable_sum += charge_amt
            calc_tax_sum += charge_tax
            continue

        # Step 1: Calculate line amount and line GST (catch non-finite / negative / invalid decimals safely)
        try:
            qty_q = quantize_qty_or_price(line.qty, field_name="qty", allow_zero=False)
            price_q = quantize_qty_or_price(line.unit_price, field_name="unit_price", allow_zero=True)
            expected_taxable = compute_line_amount(qty_q, price_q)
            expected_tax = compute_gst_amount(expected_taxable, line.gst_rate)
            expected_line_total = quantize_currency(expected_taxable + expected_tax, allow_negative=False)
            actual_taxable = quantize_currency(line.taxable_amount, field_name="line_taxable", allow_negative=False)
            actual_tax = quantize_currency(line.tax_amount, field_name="line_tax", allow_negative=False)
            actual_line_total = quantize_currency(line.line_total, field_name="line_total", allow_negative=False)
        except FinancialValueError as exc:
            findings.append(
                MatchingFindingResult(
                    finding_code="ARITHMETIC_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    actual_value=f"qty={line.qty}, unit_price={line.unit_price}, total={line.line_total}",
                    explanation=f"Line {line.line_no} contains invalid financial value: {exc}",
                )
            )
            continue

        calc_taxable_sum += expected_taxable
        calc_tax_sum += expected_tax

        # Step 2: Validate line arithmetic against line_arithmetic_tolerance
        taxable_diff = abs(actual_taxable - expected_taxable)
        if taxable_diff > config.line_arithmetic_tolerance:
            findings.append(
                MatchingFindingResult(
                    finding_code="ARITHMETIC_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    expected_value=f"{expected_taxable:.2f}",
                    actual_value=f"{actual_taxable:.2f}",
                    tolerance_value=f"{config.line_arithmetic_tolerance:.2f}",
                    amount_impact=quantize_currency(actual_taxable - expected_taxable, allow_negative=True),
                    explanation=(
                        f"Line {line.line_no} taxable amount {actual_taxable:.2f} differs from "
                        f"qty ({qty_q}) x unit_price ({price_q}) = {expected_taxable:.2f} "
                        f"by {taxable_diff:.2f}, exceeding line tolerance Rs. {config.line_arithmetic_tolerance:.2f}."
                    ),
                )
            )

        tax_diff = abs(actual_tax - expected_tax)
        if tax_diff > config.line_arithmetic_tolerance:
            findings.append(
                MatchingFindingResult(
                    finding_code="ARITHMETIC_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    expected_value=f"{expected_tax:.2f}",
                    actual_value=f"{actual_tax:.2f}",
                    tolerance_value=f"{config.line_arithmetic_tolerance:.2f}",
                    amount_impact=quantize_currency(actual_tax - expected_tax, allow_negative=True),
                    explanation=(
                        f"Line {line.line_no} GST amount {actual_tax:.2f} differs from "
                        f"{expected_taxable:.2f} x {line.gst_rate:.2f}% = {expected_tax:.2f} "
                        f"by {tax_diff:.2f}, exceeding line tolerance Rs. {config.line_arithmetic_tolerance:.2f}."
                    ),
                )
            )

        line_total_diff = abs(actual_line_total - expected_line_total)
        if line_total_diff > config.line_arithmetic_tolerance:
            findings.append(
                MatchingFindingResult(
                    finding_code="ARITHMETIC_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=line.line_no,
                    invoice_line_id=line.db_line_id,
                    expected_value=f"{expected_line_total:.2f}",
                    actual_value=f"{actual_line_total:.2f}",
                    tolerance_value=f"{config.line_arithmetic_tolerance:.2f}",
                    amount_impact=quantize_currency(actual_line_total - expected_line_total, allow_negative=True),
                    explanation=(
                        f"Line {line.line_no} total {actual_line_total:.2f} differs from expected "
                        f"{expected_line_total:.2f} by {line_total_diff:.2f}."
                    ),
                )
            )

    # Step 3: Header taxable & GST totals
    calc_taxable_q = _safe_quantize_currency(
        calc_taxable_sum,
        field_name="calculated_taxable_total",
        allow_negative=False,
        findings=findings,
    )
    calc_tax_q = _safe_quantize_currency(
        calc_tax_sum,
        field_name="calculated_tax_total",
        allow_negative=False,
        findings=findings,
    )

    ext_cgst_q = _safe_quantize_currency(
        invoice.cgst_amount if invoice.cgst_amount is not None else Decimal("0.00"),
        field_name="cgst_amount",
        allow_negative=False,
        findings=findings,
    )
    ext_sgst_q = _safe_quantize_currency(
        invoice.sgst_amount if invoice.sgst_amount is not None else Decimal("0.00"),
        field_name="sgst_amount",
        allow_negative=False,
        findings=findings,
    )
    ext_igst_q = _safe_quantize_currency(
        invoice.igst_amount if invoice.igst_amount is not None else Decimal("0.00"),
        field_name="igst_amount",
        allow_negative=False,
        findings=findings,
    )
    ext_cgst = ext_cgst_q if ext_cgst_q is not None else Decimal("0.00")
    ext_sgst = ext_sgst_q if ext_sgst_q is not None else Decimal("0.00")
    ext_igst = ext_igst_q if ext_igst_q is not None else Decimal("0.00")

    calc_cgst: Decimal = Decimal("0.00")
    calc_sgst: Decimal = Decimal("0.00")
    calc_igst: Decimal = Decimal("0.00")
    if calc_tax_q is not None:
        if invoice.tax_type == "CGST+SGST":
            half_tax = quantize_currency(calc_tax_q / Decimal("2"), allow_negative=False)
            calc_cgst = half_tax
            calc_sgst = quantize_currency(calc_tax_q - half_tax, allow_negative=False)
            calc_igst = Decimal("0.00")
        elif invoice.tax_type == "IGST":
            calc_cgst = Decimal("0.00")
            calc_sgst = Decimal("0.00")
            calc_igst = calc_tax_q
        else:
            calc_cgst = ext_cgst
            calc_sgst = ext_sgst
            calc_igst = ext_igst

    if invoice.taxable_value is not None and invoice.lines:
        ext_taxable = _safe_quantize_currency(
            invoice.taxable_value,
            field_name="taxable_value",
            allow_negative=False,
            findings=findings,
        )
        if ext_taxable is not None and calc_taxable_q is not None and abs(ext_taxable - calc_taxable_q) > config.line_arithmetic_tolerance:
            findings.append(
                MatchingFindingResult(
                    finding_code="ARITHMETIC_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=f"{calc_taxable_q:.2f}",
                    actual_value=f"{ext_taxable:.2f}",
                    tolerance_value=f"{config.line_arithmetic_tolerance:.2f}",
                    amount_impact=_safe_impact(ext_taxable - calc_taxable_q),
                    explanation=(
                        f"Invoice header taxable value {ext_taxable:.2f} differs from sum of lines "
                        f"{calc_taxable_q:.2f}."
                    ),
                )
            )

    ext_tax_total_q = _safe_quantize_currency(
        ext_cgst + ext_sgst + ext_igst,
        field_name="header_tax_total",
        allow_negative=False,
        findings=findings,
    )

    if invoice.lines and ext_tax_total_q is not None and calc_tax_q is not None and abs(ext_tax_total_q - calc_tax_q) > config.line_arithmetic_tolerance:
        findings.append(
            MatchingFindingResult(
                finding_code="ARITHMETIC_MISMATCH",
                severity="Blocker",
                is_overridable=False,
                expected_value=f"{calc_tax_q:.2f}",
                actual_value=f"{ext_tax_total_q:.2f}",
                tolerance_value=f"{config.line_arithmetic_tolerance:.2f}",
                amount_impact=_safe_impact(ext_tax_total_q - calc_tax_q),
                explanation=(
                    f"Invoice header tax total {ext_tax_total_q:.2f} (CGST+SGST+IGST) differs from "
                    f"calculated line GST sum {calc_tax_q:.2f}."
                ),
            )
        )

    if invoice.tax_type == "CGST+SGST" and (
        ext_igst > Decimal("0.00") or abs(ext_cgst - ext_sgst) > config.line_arithmetic_tolerance
    ):
        findings.append(
            MatchingFindingResult(
                finding_code="GST_MISMATCH",
                severity="Blocker",
                is_overridable=False,
                expected_value="Equal CGST and SGST with IGST = 0.00",
                actual_value=f"CGST={ext_cgst:.2f}, SGST={ext_sgst:.2f}, IGST={ext_igst:.2f}",
                explanation="CGST+SGST invoice has mismatched IGST or unequal CGST/SGST tax split.",
            )
        )
    elif invoice.tax_type == "IGST" and (ext_cgst > Decimal("0.00") or ext_sgst > Decimal("0.00")):
        findings.append(
            MatchingFindingResult(
                finding_code="GST_MISMATCH",
                severity="Blocker",
                is_overridable=False,
                expected_value="CGST = 0.00 and SGST = 0.00 for IGST invoice",
                actual_value=f"CGST={ext_cgst:.2f}, SGST={ext_sgst:.2f}, IGST={ext_igst:.2f}",
                explanation="IGST invoice unexpectedly includes non-zero CGST or SGST.",
            )
        )

    # Step 4: One explicitly labelled Round Off / Rounding Adjustment (<= max_round_off_abs)
    valid_round_off = Decimal("0.00")
    hdr_ro_q: Optional[Decimal] = None
    if invoice.round_off_amount is not None:
        hdr_ro_q = _safe_quantize_currency(
            invoice.round_off_amount,
            field_name="round_off_amount",
            allow_negative=True,
            findings=findings,
            finding_code="INVALID_ROUND_OFF",
        )

    if len(round_off_lines) > 1:
        total_ro: Decimal = Decimal("0.00")
        for rl in round_off_lines:
            q_rl = _safe_quantize_currency(
                rl.line_total,
                field_name="round_off_line_total",
                allow_negative=True,
                findings=findings,
                finding_code="INVALID_ROUND_OFF",
                line_no=rl.line_no,
                invoice_line_id=rl.db_line_id,
            )
            if q_rl is not None:
                total_ro += q_rl
        findings.append(
            MatchingFindingResult(
                finding_code="INVALID_ROUND_OFF",
                severity="Blocker",
                is_overridable=False,
                expected_value="At most 1 Round Off line",
                actual_value=f"{len(round_off_lines)} round-off lines totaling {total_ro:.2f}",
                tolerance_value=f"{config.max_round_off_abs:.2f}",
                amount_impact=_safe_impact(total_ro),
                explanation="Multiple supplier round-off lines detected; at most one is permitted.",
            )
        )
    elif len(round_off_lines) == 1:
        ro = round_off_lines[0]
        ro_amt = _safe_quantize_currency(
            ro.line_total,
            field_name="round_off_line_total",
            allow_negative=True,
            findings=findings,
            finding_code="INVALID_ROUND_OFF",
            line_no=ro.line_no,
            invoice_line_id=ro.db_line_id,
        )
        has_valid_label = ro.is_explicit_round_off_label and is_explicit_round_off_label(ro.item_name)
        if ro_amt is None:
            pass
        elif not has_valid_label:
            findings.append(
                MatchingFindingResult(
                    finding_code="INVALID_ROUND_OFF",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=ro.line_no,
                    invoice_line_id=ro.db_line_id,
                    expected_value="Explicit 'Round Off' / 'Rounding Adjustment' label",
                    actual_value=ro.item_name or "<blank>",
                    tolerance_value=f"{config.max_round_off_abs:.2f}",
                    amount_impact=ro_amt,
                    explanation="Unlabelled or ambiguously labelled round-off line cannot be automatically accepted.",
                )
            )
        elif abs(ro_amt) > config.max_round_off_abs:
            findings.append(
                MatchingFindingResult(
                    finding_code="INVALID_ROUND_OFF",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=ro.line_no,
                    invoice_line_id=ro.db_line_id,
                    expected_value=f"|round_off| <= {config.max_round_off_abs:.2f}",
                    actual_value=f"{ro_amt:.2f}",
                    tolerance_value=f"{config.max_round_off_abs:.2f}",
                    amount_impact=ro_amt,
                    explanation=(
                        f"Round-off adjustment {ro_amt:.2f} exceeds maximum permitted adjustment "
                        f"of +/- Rs. {config.max_round_off_abs:.2f}."
                    ),
                )
            )
        elif hdr_ro_q is not None and hdr_ro_q != ro_amt:
            findings.append(
                MatchingFindingResult(
                    finding_code="INVALID_ROUND_OFF",
                    severity="Blocker",
                    is_overridable=False,
                    line_no=ro.line_no,
                    invoice_line_id=ro.db_line_id,
                    expected_value=f"{ro_amt:.2f}",
                    actual_value=f"{hdr_ro_q:.2f}",
                    amount_impact=_safe_impact(hdr_ro_q - ro_amt),
                    explanation=(
                        f"Header round_off_amount ({hdr_ro_q:.2f}) disagrees with round-off line ({ro_amt:.2f}); "
                        "prevented double counting."
                    ),
                )
            )
        else:
            valid_round_off = ro_amt
            findings.append(
                MatchingFindingResult(
                    finding_code="SUPPLIER_ROUND_OFF_APPLIED",
                    severity="Info",
                    is_overridable=False,
                    line_no=ro.line_no,
                    invoice_line_id=ro.db_line_id,
                    expected_value=f"|round_off| <= {config.max_round_off_abs:.2f}",
                    actual_value=f"{valid_round_off:.2f}",
                    amount_impact=valid_round_off,
                    explanation=f"Permitted supplier round-off '{ro.item_name}' of {valid_round_off:.2f} recorded.",
                )
            )
    elif hdr_ro_q is not None and hdr_ro_q != Decimal("0.00"):
        findings.append(
            MatchingFindingResult(
                finding_code="INVALID_ROUND_OFF",
                severity="Blocker",
                is_overridable=False,
                expected_value="0.00 (no explicitly labelled Round Off line present)",
                actual_value=f"{hdr_ro_q:.2f}",
                tolerance_value=f"{config.max_round_off_abs:.2f}",
                amount_impact=hdr_ro_q,
                explanation=(
                    f"Header round_off_amount {hdr_ro_q:.2f} lacks a single explicitly labelled Round Off line."
                ),
            )
        )

    # Step 5: Resulting payable total vs extracted grand total (anti-double-counting: ONLY invoice_total_tolerance!)
    ext_grand: Optional[Decimal] = (
        _safe_quantize_currency(
            invoice.grand_total,
            field_name="grand_total",
            allow_negative=False,
            findings=findings,
        )
        if invoice.grand_total is not None
        else None
    )
    if invoice.grand_total is None:
        findings.append(
            MatchingFindingResult(
                finding_code="MISSING_GRAND_TOTAL",
                severity="Warning",
                is_overridable=False,
                requires_needs_review=True,
                explanation="Extracted grand total is missing; routed to Needs Review.",
            )
        )

    payable_q: Optional[Decimal] = None
    if calc_taxable_q is not None and calc_tax_q is not None:
        payable_q = _safe_quantize_currency(
            calc_taxable_q + calc_tax_q + valid_round_off,
            field_name="calculated_payable_total",
            allow_negative=True,
            findings=findings,
        )

    grand_diff: Optional[Decimal] = None
    if ext_grand is not None and payable_q is not None and invoice.lines:
        grand_diff = _safe_impact(ext_grand - payable_q)
        if grand_diff is None or abs(grand_diff) > config.invoice_total_tolerance:
            findings.append(
                MatchingFindingResult(
                    finding_code="ARITHMETIC_MISMATCH",
                    severity="Blocker",
                    is_overridable=False,
                    expected_value=f"{payable_q:.2f}",
                    actual_value=f"{ext_grand:.2f}",
                    tolerance_value=f"{config.invoice_total_tolerance:.2f}",
                    amount_impact=grand_diff,
                    explanation=(
                        f"Extracted grand total {ext_grand:.2f} differs from calculated payable total "
                        f"{payable_q:.2f} (taxable {calc_taxable_q:.2f} + GST {calc_tax_q:.2f} "
                        f"+ round-off {valid_round_off:.2f}), exceeding invoice total tolerance "
                        f"Rs. {config.invoice_total_tolerance:.2f}."
                    ),
                )
            )

    if calc_taxable_q is None or calc_tax_q is None or ext_tax_total_q is None or payable_q is None:
        return None, findings

    summary = FinancialSummaryResult(
        calculated_taxable_total=calc_taxable_q,
        calculated_tax_total=calc_tax_q,
        calculated_cgst=calc_cgst,
        calculated_sgst=calc_sgst,
        calculated_igst=calc_igst,
        valid_round_off_applied=valid_round_off,
        calculated_payable_total=payable_q,
        extracted_grand_total=ext_grand,
        grand_total_variance=grand_diff,
        round_off_line_count=len(round_off_lines),
    )
    return summary, findings
