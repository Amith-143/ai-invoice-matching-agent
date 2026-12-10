"""Unit tests for Decimal precision, ROUND_HALF_UP, bounds, overflow, normalization, and JSON serialization."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.decimal_utils import (
    FinancialValueError,
    MAX_MONEY_AMOUNT,
    MAX_QUANTITY,
    MAX_UNIT_PRICE,
    compute_gst_amount,
    compute_line_amount,
    format_money_str,
    normalize_invoice_number,
    parse_decimal,
    quantize_currency,
    quantize_qty_or_price,
)
from app.schemas.financial import FinancialSummaryDto, MonetaryLineInput


def test_round_half_up_currency() -> None:
    assert quantize_currency(Decimal("10.005")) == Decimal("10.01")
    assert quantize_currency(Decimal("10.004")) == Decimal("10.00")
    assert quantize_currency(Decimal("-0.005"), allow_negative=True) == Decimal("-0.01")
    assert quantize_currency(Decimal("-0.001"), allow_negative=True) == Decimal("0.00")
    assert quantize_currency("-0.00", allow_negative=False) == Decimal("0.00")


def test_intermediate_multiplication_precision_and_line_math() -> None:
    # 3 * 33.3350 = 100.0050 -> ROUND_HALF_UP -> 100.01 (not 100.00)
    assert compute_line_amount(Decimal("3"), Decimal("33.3350")) == Decimal("100.01")
    # 10 * 100.0040 = 1000.0400 -> 1000.04
    assert compute_line_amount(Decimal("10"), Decimal("100.0040")) == Decimal("1000.04")
    # GST calculation: 146200.00 * 12% = 17544.00
    assert compute_gst_amount(Decimal("146200.00"), Decimal("12.00")) == Decimal("17544.00")


def test_max_supported_boundaries() -> None:
    assert quantize_qty_or_price(MAX_QUANTITY, max_value=MAX_QUANTITY, allow_zero=False) == Decimal(
        "9999999999.9999"
    )
    assert quantize_qty_or_price(MAX_UNIT_PRICE, max_value=MAX_UNIT_PRICE) == Decimal(
        "9999999999.9999"
    )
    assert quantize_currency(MAX_MONEY_AMOUNT) == Decimal("999999999999.99")
    assert compute_line_amount(Decimal("9999999999.9999"), Decimal("1.00")) == Decimal("10000000000.00")


def test_overflow_rejected_before_db() -> None:
    with pytest.raises(FinancialValueError, match="overflows DECIMAL\\(14,2\\)"):
        quantize_currency(Decimal("1000000000000.00"))

    with pytest.raises(FinancialValueError, match="overflows DECIMAL\\(14,2\\)"):
        compute_line_amount(MAX_QUANTITY, MAX_UNIT_PRICE)

    with pytest.raises(FinancialValueError, match="exceeds DECIMAL\\(14,4\\) maximum"):
        quantize_qty_or_price(Decimal("10000000000.0000"), max_value=MAX_QUANTITY)


@pytest.mark.parametrize(
    "bad_val",
    [
        10.5,              # float prohibited
        True,              # bool prohibited
        Decimal("NaN"),    # NaN prohibited
        Decimal("Infinity"),
        Decimal("-Infinity"),
        "NaN",
        "Infinity",
        "not-a-number",
        "1_000.00",
        "",
        "-1.00",           # negative prohibited by default
    ],
)
def test_invalid_values_rejected(bad_val) -> None:
    with pytest.raises(FinancialValueError):
        parse_decimal(bad_val, field_name="test_field", allow_negative=False)


def test_zero_quantity_rejected() -> None:
    with pytest.raises(FinancialValueError, match="zero is not allowed"):
        compute_line_amount(Decimal("0"), Decimal("100.00"))
    with pytest.raises(FinancialValueError, match="greater than zero"):
        compute_line_amount(Decimal("0.00001"), Decimal("100.00"))


def test_pydantic_dto_serializes_money_as_decimal_strings() -> None:
    dto = FinancialSummaryDto(
        taxable_value="137500.00",
        cgst_amount="12375.00",
        sgst_amount="12375.00",
        igst_amount="0",
        round_off_amount="-0.06",
        grand_total="162249.94",
    )
    raw_json = dto.model_dump_json()
    parsed = json.loads(raw_json)
    assert parsed == {
        "taxable_value": "137500.00",
        "cgst_amount": "12375.00",
        "sgst_amount": "12375.00",
        "igst_amount": "0.00",
        "round_off_amount": "-0.06",
        "grand_total": "162249.94",
    }
    assert all(isinstance(v, str) for v in parsed.values())
    assert format_money_str(Decimal("42.5")) == "42.50"
    assert format_money_str(None) is None


def test_pydantic_rejects_float_and_overflow_in_line_dto() -> None:
    with pytest.raises(ValidationError):
        MonetaryLineInput(qty=10.5, unit_price="100.00", gst_rate="18.00")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        MonetaryLineInput(qty="9999999999.9999", unit_price="9999999999.9999", gst_rate="18.00")


def test_invoice_number_normalization_rules() -> None:
    assert normalize_invoice_number("  sbp / 26-27 / 0417  ") == "SBP/26-27/0417"
    assert normalize_invoice_number("inv-0042") == "INV-0042"
    # Hyphens and slashes are preserved and NOT treated as equivalent
    assert normalize_invoice_number("INV-0042") != normalize_invoice_number("INV/0042")
    # Leading zeros preserved
    assert normalize_invoice_number("00123") == "00123"
