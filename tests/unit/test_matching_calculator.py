"""Unit tests for Stage 3 5-step Decimal calculator, tolerances, round-off, and anti-double-counting."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.matching.calculator import (
    compute_price_variance_impact,
    compute_unit_price_tolerance,
    run_five_step_financial_checks,
)
from app.matching.contracts import InvoiceLineInput, InvoiceMatchInput, ToleranceConfig


def test_unit_price_tolerance_percentage_vs_floor() -> None:
    cfg = ToleranceConfig()
    # 1% of 265.00 = 2.65 (> 0.50 floor)
    assert compute_unit_price_tolerance(Decimal("265.0000"), cfg) == Decimal("2.6500")
    # 1% of 20.00 = 0.20 (< 0.50 floor) -> floor 0.50 applies
    assert compute_unit_price_tolerance(Decimal("20.0000"), cfg) == Decimal("0.50")


def test_price_variance_impact_decimal_rounding() -> None:
    base, gst, total = compute_price_variance_impact(
        invoice_unit_price=Decimal("289.0000"),
        po_unit_price=Decimal("265.0000"),
        billed_qty=Decimal("400.0000"),
        gst_rate=Decimal("12.00"),
    )
    assert base == Decimal("9600.00")
    assert gst == Decimal("1152.00")
    assert total == Decimal("10752.00")


def test_five_step_sequence_with_valid_labelled_round_off() -> None:
    cfg = ToleranceConfig()
    inv = InvoiceMatchInput(
        invoice_number_raw="INV-RO-1",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("1100.05"),
        igst_amount=Decimal("198.01"),
        round_off_amount=Decimal("-0.06"),
        grand_total=Decimal("1298.00"),
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Item A",
                hsn_code="4819",
                qty=Decimal("10"),
                unit_price=Decimal("100.004"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("1000.04"),
                tax_amount=Decimal("180.01"),
                line_total=Decimal("1180.05"),
            ),
            InvoiceLineInput(
                line_no=2,
                item_name="Item B",
                hsn_code="4819",
                qty=Decimal("3"),
                unit_price=Decimal("33.335"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.01"),
                tax_amount=Decimal("18.00"),
                line_total=Decimal("118.01"),
            ),
            InvoiceLineInput(
                line_no=3,
                line_type="ROUND_OFF",
                item_name="Round Off",
                line_total=Decimal("-0.06"),
                is_explicit_round_off_label=True,
            ),
        ),
    )
    summary, findings = run_five_step_financial_checks(inv, cfg)
    assert summary.calculated_taxable_total == Decimal("1100.05")
    assert summary.calculated_tax_total == Decimal("198.01")
    assert summary.valid_round_off_applied == Decimal("-0.06")
    assert summary.calculated_payable_total == Decimal("1298.00")
    assert summary.grand_total_variance == Decimal("0.00")
    assert [f.severity for f in findings] == ["Info"]
    assert findings[0].finding_code == "SUPPLIER_ROUND_OFF_APPLIED"


def test_anti_double_counting_round_off_and_total_tolerance_never_stack() -> None:
    """Valid -1.00 round-off + 1.05 extra drift on grand total must fail (1.05 > 1.00 tolerance)."""
    cfg = ToleranceConfig()
    inv = InvoiceMatchInput(
        invoice_number_raw="INV-NODBL",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("1000.00"),
        igst_amount=Decimal("180.00"),
        round_off_amount=Decimal("-1.00"),
        grand_total=Decimal("1180.05"),  # payable is 1179.00 -> drift +1.05 > 1.00
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Widget",
                hsn_code="4819",
                qty=Decimal("10"),
                unit_price=Decimal("100.00"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("1000.00"),
                tax_amount=Decimal("180.00"),
                line_total=Decimal("1180.00"),
            ),
            InvoiceLineInput(
                line_no=2,
                line_type="ROUND_OFF",
                item_name="Rounding Adjustment",
                line_total=Decimal("-1.00"),
            ),
        ),
    )
    summary, findings = run_five_step_financial_checks(inv, cfg)
    assert summary.calculated_payable_total == Decimal("1179.00")
    assert summary.grand_total_variance == Decimal("1.05")
    assert any(f.finding_code == "ARITHMETIC_MISMATCH" and f.severity == "Blocker" for f in findings)


@pytest.mark.parametrize(
    ("label", "ro_amt", "expected_code"),
    [
        ("Misc Adjustment", Decimal("-0.50"), "INVALID_ROUND_OFF"),
        ("Round Off", Decimal("1.01"), "INVALID_ROUND_OFF"),
        ("Round Off", Decimal("-1.50"), "INVALID_ROUND_OFF"),
    ],
)
def test_unlabelled_or_excess_round_off_rejected(label: str, ro_amt: Decimal, expected_code: str) -> None:
    cfg = ToleranceConfig()
    inv = InvoiceMatchInput(
        invoice_number_raw="INV-BADRO",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        grand_total=Decimal("118.00") + ro_amt,
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Box",
                hsn_code="4819",
                qty=Decimal("10"),
                unit_price=Decimal("10.00"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.00"),
                tax_amount=Decimal("18.00"),
                line_total=Decimal("118.00"),
            ),
            InvoiceLineInput(
                line_no=2,
                line_type="ROUND_OFF",
                item_name=label,
                line_total=ro_amt,
            ),
        ),
    )
    _, findings = run_five_step_financial_checks(inv, cfg)
    assert any(f.finding_code == expected_code and f.severity == "Blocker" and not f.is_overridable for f in findings)


def test_line_and_grand_total_tolerance_boundaries() -> None:
    cfg = ToleranceConfig()
    # Line diff 0.05 passes; 0.06 fails
    inv_ok = InvoiceMatchInput(
        invoice_number_raw="INV-TOL-OK",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        grand_total=Decimal("119.00"),  # +1.00 within grand total tolerance
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Box",
                hsn_code="4819",
                qty=Decimal("10"),
                unit_price=Decimal("10.00"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.05"),  # +0.05 within line tolerance
                tax_amount=Decimal("18.00"),
                line_total=Decimal("118.05"),
            ),
        ),
    )
    _, f_ok = run_five_step_financial_checks(inv_ok, cfg)
    assert not any(f.severity == "Blocker" for f in f_ok)

    inv_bad = InvoiceMatchInput(
        invoice_number_raw="INV-TOL-BAD",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        grand_total=Decimal("119.01"),  # +1.01 exceeds 1.00 tolerance
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Box",
                hsn_code="4819",
                qty=Decimal("10"),
                unit_price=Decimal("10.00"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.06"),  # +0.06 exceeds 0.05 tolerance
                tax_amount=Decimal("18.00"),
                line_total=Decimal("118.06"),
            ),
        ),
    )
    _, f_bad = run_five_step_financial_checks(inv_bad, cfg)
    blockers = [f for f in f_bad if f.finding_code == "ARITHMETIC_MISMATCH" and f.severity == "Blocker"]
    assert len(blockers) >= 2


@pytest.mark.parametrize(
    "bad_val",
    [Decimal("NaN"), Decimal("Infinity"), Decimal("-5.00")],
)
def test_non_finite_and_negative_financial_values_return_structured_blockers(bad_val: Decimal) -> None:
    cfg = ToleranceConfig()
    inv = InvoiceMatchInput(
        invoice_number_raw="INV-BADVAL",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        grand_total=bad_val if (bad_val.is_finite() and bad_val < 0) else Decimal("118.00"),
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Box",
                hsn_code="4819",
                qty=bad_val,
                unit_price=Decimal("10.00"),
                gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.00"),
                tax_amount=Decimal("18.00"),
                line_total=Decimal("118.00"),
            ),
        ),
    )
    _summary, findings = run_five_step_financial_checks(inv, cfg)
    assert any(f.finding_code == "ARITHMETIC_MISMATCH" and f.severity == "Blocker" and not f.is_overridable for f in findings)


def test_additional_charge_arithmetic_mismatch_exceeding_tolerance() -> None:
    cfg = ToleranceConfig()
    inv = InvoiceMatchInput(
        invoice_number_raw="INV-CHG-ARITH",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("500.00"),
        igst_amount=Decimal("90.00"),
        grand_total=Decimal("590.00"),
        lines=(
            InvoiceLineInput(
                line_no=1,
                line_type="ADDITIONAL_CHARGE",
                item_name="Freight Charges",
                taxable_amount=Decimal("500.00"),
                tax_amount=Decimal("90.00"),
                line_total=Decimal("591.00"),  # Differs from 500 + 90 = 590 by 1.00 (> 0.05)
            ),
        ),
    )
    _, findings = run_five_step_financial_checks(inv, cfg)
    assert any(
        f.finding_code == "ARITHMETIC_MISMATCH" and f.line_no == 1 and f.severity == "Blocker" and not f.is_overridable
        for f in findings
    )


def test_multiple_round_off_lines_and_header_mismatch_rejected() -> None:
    cfg = ToleranceConfig()
    inv_multi = InvoiceMatchInput(
        invoice_number_raw="INV-MULTIRO",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        grand_total=Decimal("117.50"),
        lines=(
            InvoiceLineInput(
                line_no=1, item_name="Box", hsn_code="4819", qty=Decimal("10"),
                unit_price=Decimal("10.00"), gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.00"), tax_amount=Decimal("18.00"), line_total=Decimal("118.00"),
            ),
            InvoiceLineInput(line_no=2, line_type="ROUND_OFF", item_name="Round Off", line_total=Decimal("-0.25")),
            InvoiceLineInput(line_no=3, line_type="ROUND_OFF", item_name="Round Off", line_total=Decimal("-0.25")),
        ),
    )
    _, f_multi = run_five_step_financial_checks(inv_multi, cfg)
    assert any(f.finding_code == "INVALID_ROUND_OFF" and not f.is_overridable for f in f_multi)

    # Header round_off_amount disagrees with single round-off line
    inv_hdr_mismatch = InvoiceMatchInput(
        invoice_number_raw="INV-HDRRO",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        round_off_amount=Decimal("-0.90"),
        grand_total=Decimal("117.50"),
        lines=(
            InvoiceLineInput(
                line_no=1, item_name="Box", hsn_code="4819", qty=Decimal("10"),
                unit_price=Decimal("10.00"), gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.00"), tax_amount=Decimal("18.00"), line_total=Decimal("118.00"),
            ),
            InvoiceLineInput(line_no=2, line_type="ROUND_OFF", item_name="Round Off", line_total=Decimal("-0.50")),
        ),
    )
    _, f_hdr = run_five_step_financial_checks(inv_hdr_mismatch, cfg)
    assert any(f.finding_code == "INVALID_ROUND_OFF" and not f.is_overridable for f in f_hdr)

    # Header round_off_amount present with no labelled Round Off line
    inv_hdr_only = InvoiceMatchInput(
        invoice_number_raw="INV-HDRONLY",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("100.00"),
        igst_amount=Decimal("18.00"),
        round_off_amount=Decimal("-0.50"),
        grand_total=Decimal("117.50"),
        lines=(
            InvoiceLineInput(
                line_no=1, item_name="Box", hsn_code="4819", qty=Decimal("10"),
                unit_price=Decimal("10.00"), gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.00"), tax_amount=Decimal("18.00"), line_total=Decimal("118.00"),
            ),
        ),
    )
    _, f_only = run_five_step_financial_checks(inv_hdr_only, cfg)
    assert any(f.finding_code == "INVALID_ROUND_OFF" and not f.is_overridable for f in f_only)


def test_aggregate_summation_overflow_paths_return_structured_blockers() -> None:
    """Individually valid DECIMAL(14,2) lines whose sums overflow DECIMAL(14,2) must emit Blockers cleanly."""
    cfg = ToleranceConfig()

    # 1. calculated_taxable_total overflow: two valid 600B lines -> 1.2T > 999,999,999,999.99
    inv_taxable_overflow = InvoiceMatchInput(
        invoice_number_raw="INV-OVF-TAXABLE",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("999999999999.99"),
        igst_amount=Decimal("0.00"),
        grand_total=Decimal("999999999999.99"),
        lines=(
            InvoiceLineInput(
                line_no=1, item_name="Item 1", hsn_code="4819", qty=Decimal("1000"),
                unit_price=Decimal("600000000.00"), gst_rate=Decimal("0.00"),
                taxable_amount=Decimal("600000000000.00"), tax_amount=Decimal("0.00"),
                line_total=Decimal("600000000000.00"),
            ),
            InvoiceLineInput(
                line_no=2, item_name="Item 2", hsn_code="4819", qty=Decimal("1000"),
                unit_price=Decimal("600000000.00"), gst_rate=Decimal("0.00"),
                taxable_amount=Decimal("600000000000.00"), tax_amount=Decimal("0.00"),
                line_total=Decimal("600000000000.00"),
            ),
        ),
    )
    sum1, f1 = run_five_step_financial_checks(inv_taxable_overflow, cfg)
    assert sum1 is None
    assert any(
        f.finding_code == "ARITHMETIC_MISMATCH"
        and f.severity == "Blocker"
        and not f.is_overridable
        and "calculated_taxable_total" in f.explanation
        for f in f1
    )

    # 2. calculated_tax_total overflow: 2 valid ADDITIONAL_CHARGE lines with 600B tax each
    inv_tax_overflow = InvoiceMatchInput(
        invoice_number_raw="INV-OVF-TAX",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("200.00"),
        igst_amount=Decimal("999999999999.99"),
        grand_total=Decimal("999999999999.99"),
        lines=(
            InvoiceLineInput(
                line_no=1, line_type="ADDITIONAL_CHARGE", item_name="Charge A",
                taxable_amount=Decimal("100.00"), tax_amount=Decimal("600000000000.00"),
                line_total=Decimal("600000000100.00"),
            ),
            InvoiceLineInput(
                line_no=2, line_type="ADDITIONAL_CHARGE", item_name="Charge B",
                taxable_amount=Decimal("100.00"), tax_amount=Decimal("600000000000.00"),
                line_total=Decimal("600000000100.00"),
            ),
        ),
    )
    sum2, f2 = run_five_step_financial_checks(inv_tax_overflow, cfg)
    assert sum2 is None
    assert any(
        f.finding_code == "ARITHMETIC_MISMATCH"
        and f.severity == "Blocker"
        and not f.is_overridable
        and "calculated_tax_total" in f.explanation
        for f in f2
    )

    # 3. header_tax_total overflow: valid cgst 600B + sgst 600B = 1.2T
    inv_hdr_tax_ovf = InvoiceMatchInput(
        invoice_number_raw="INV-OVF-HDRTAX",
        invoice_date=date(2026, 11, 10),
        tax_type="CGST+SGST",
        taxable_value=Decimal("100.00"),
        cgst_amount=Decimal("600000000000.00"),
        sgst_amount=Decimal("600000000000.00"),
        grand_total=Decimal("100.00"),
        lines=(
            InvoiceLineInput(
                line_no=1, item_name="Box", hsn_code="4819", qty=Decimal("10"),
                unit_price=Decimal("10.00"), gst_rate=Decimal("18"),
                taxable_amount=Decimal("100.00"), tax_amount=Decimal("18.00"), line_total=Decimal("118.00"),
            ),
        ),
    )
    sum3, f3 = run_five_step_financial_checks(inv_hdr_tax_ovf, cfg)
    assert sum3 is None
    assert any(
        f.finding_code == "ARITHMETIC_MISMATCH"
        and f.severity == "Blocker"
        and not f.is_overridable
        and "header_tax_total" in f.explanation
        for f in f3
    )

    # 4. calculated_payable_total overflow with individually valid lines & sums:
    #    Line 1: 500B + 90B = 590B (valid); Line 2: 400B + 72B = 472B (valid)
    #    Sum taxable = 900B (valid), Sum tax = 162B (valid), Payable = 1062B > DECIMAL(14,2)!
    inv_payable_ovf = InvoiceMatchInput(
        invoice_number_raw="INV-OVF-PAYABLE",
        invoice_date=date(2026, 11, 10),
        tax_type="IGST",
        taxable_value=Decimal("900000000000.00"),
        igst_amount=Decimal("162000000000.00"),
        grand_total=Decimal("999999999999.99"),
        lines=(
            InvoiceLineInput(
                line_no=1, item_name="Box A", hsn_code="4819", qty=Decimal("1000"),
                unit_price=Decimal("500000000.00"), gst_rate=Decimal("18.00"),
                taxable_amount=Decimal("500000000000.00"),
                tax_amount=Decimal("90000000000.00"),
                line_total=Decimal("590000000000.00"),
            ),
            InvoiceLineInput(
                line_no=2, item_name="Box B", hsn_code="4819", qty=Decimal("1000"),
                unit_price=Decimal("400000000.00"), gst_rate=Decimal("18.00"),
                taxable_amount=Decimal("400000000000.00"),
                tax_amount=Decimal("72000000000.00"),
                line_total=Decimal("472000000000.00"),
            ),
        ),
    )
    sum4, f4 = run_five_step_financial_checks(inv_payable_ovf, cfg)
    assert sum4 is None
    assert any(
        f.finding_code == "ARITHMETIC_MISMATCH"
        and f.severity == "Blocker"
        and not f.is_overridable
        and "calculated_payable_total" in f.explanation
        for f in f4
    )
