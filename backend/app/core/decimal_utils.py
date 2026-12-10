"""Strict Decimal precision, bounds validation, rounding, and API serialization."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, PlainSerializer

# Precision bounds matching docs/technical-specification.md §3.1
CURRENCY_QUANTUM = Decimal("0.01")
RATE_QTY_QUANTUM = Decimal("0.0001")
GST_RATE_QUANTUM = Decimal("0.01")

MAX_QUANTITY = Decimal("9999999999.9999")       # DECIMAL(14, 4)
MAX_UNIT_PRICE = Decimal("9999999999.9999")     # DECIMAL(14, 4)
MAX_MONEY_AMOUNT = Decimal("999999999999.99")   # DECIMAL(14, 2)
MIN_MONEY_AMOUNT = Decimal("-999999999999.99")  # DECIMAL(14, 2)
MIN_GST_RATE = Decimal("0.00")
MAX_GST_RATE = Decimal("100.00")
INTERMEDIATE_PRECISION = 28


class FinancialValueError(ValueError):
    """Raised when a financial value is non-finite, float, out-of-range, or invalid."""


def parse_decimal(
    value: Any,
    *,
    field_name: str = "value",
    allow_negative: bool = False,
    allow_zero: bool = True,
    min_value: Decimal | None = None,
    max_value: Decimal | None = None,
) -> Decimal:
    """Parse int/str/Decimal into a finite Decimal while explicitly rejecting float/bool."""
    if isinstance(value, bool):
        raise FinancialValueError(f"{field_name}: boolean is not a valid financial value.")
    if isinstance(value, float):
        raise FinancialValueError(
            f"{field_name}: binary float is prohibited for financial values; pass str, int, or Decimal."
        )

    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise FinancialValueError(f"{field_name}: empty string is not a valid decimal.")
        if "_" in cleaned:
            raise FinancialValueError(f"{field_name}: underscores are not allowed in decimal literal {value!r}.")
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise FinancialValueError(f"{field_name}: invalid decimal literal {value!r}.") from exc
    else:
        raise FinancialValueError(f"{field_name}: unsupported type {type(value).__name__}.")

    if not dec.is_finite():
        raise FinancialValueError(f"{field_name}: NaN and Infinity are prohibited.")

    if not allow_negative and dec < Decimal("0"):
        raise FinancialValueError(f"{field_name}: negative values are not allowed ({dec}).")
    if not allow_zero and dec == Decimal("0"):
        raise FinancialValueError(f"{field_name}: zero is not allowed.")
    if min_value is not None and dec < min_value:
        raise FinancialValueError(f"{field_name}: {dec} is below minimum {min_value}.")
    if max_value is not None and dec > max_value:
        raise FinancialValueError(f"{field_name}: {dec} exceeds maximum {max_value}.")

    return dec


def quantize_currency(value: Decimal, *, field_name: str = "amount", allow_negative: bool = False) -> Decimal:
    """Round monetary amount to 2 decimal places using ROUND_HALF_UP and check DECIMAL(14,2) bounds."""
    dec = parse_decimal(value, field_name=field_name, allow_negative=allow_negative)
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        rounded = dec.quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)

    if rounded > MAX_MONEY_AMOUNT or rounded < MIN_MONEY_AMOUNT:
        raise FinancialValueError(
            f"{field_name}: rounded amount {rounded} overflows DECIMAL(14,2) bounds."
        )
    if rounded == Decimal("0.00"):
        return Decimal("0.00")
    if not allow_negative and rounded < Decimal("0.00"):
        raise FinancialValueError(f"{field_name}: negative amount not allowed ({rounded}).")
    return rounded


def quantize_qty_or_price(
    value: Decimal,
    *,
    field_name: str = "value",
    max_value: Decimal = MAX_UNIT_PRICE,
    allow_zero: bool = True,
) -> Decimal:
    """Round quantity or unit price to 4 decimal places using ROUND_HALF_UP and check DECIMAL(14,4) bounds."""
    dec = parse_decimal(value, field_name=field_name, allow_negative=False, allow_zero=allow_zero)
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        rounded = dec.quantize(RATE_QTY_QUANTUM, rounding=ROUND_HALF_UP)
    if not allow_zero and rounded == Decimal("0.0000"):
        raise FinancialValueError(f"{field_name}: must be greater than zero.")
    if rounded == Decimal("0.0000"):
        return Decimal("0.0000")
    if rounded > max_value:
        raise FinancialValueError(f"{field_name}: {rounded} exceeds DECIMAL(14,4) maximum {max_value}.")
    return rounded


def compute_line_amount(qty: Decimal, unit_price: Decimal) -> Decimal:
    """Multiply qty * unit_price with 28-digit Decimal precision and round ROUND_HALF_UP to 2 d.p."""
    q = quantize_qty_or_price(qty, field_name="qty", max_value=MAX_QUANTITY, allow_zero=False)
    p = quantize_qty_or_price(unit_price, field_name="unit_price", max_value=MAX_UNIT_PRICE, allow_zero=True)
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        product = q * p
    return quantize_currency(product, field_name="line_amount", allow_negative=False)


def compute_gst_amount(taxable_amount: Decimal, gst_rate: Decimal) -> Decimal:
    """Calculate GST tax from taxable amount and percentage rate using ROUND_HALF_UP to 2 d.p."""
    taxable = quantize_currency(taxable_amount, field_name="taxable_amount", allow_negative=False)
    rate = parse_decimal(
        gst_rate,
        field_name="gst_rate",
        allow_negative=False,
        min_value=MIN_GST_RATE,
        max_value=MAX_GST_RATE,
    )
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        raw_tax = taxable * (rate / Decimal("100"))
    return quantize_currency(raw_tax, field_name="tax_amount", allow_negative=False)


def format_money_str(value: Decimal | None) -> str | None:
    """Serialize monetary Decimal as a 2-decimal string for JSON API responses (never float)."""
    if value is None:
        return None
    return f"{quantize_currency(value, allow_negative=True):.2f}"


def normalize_invoice_number(raw: str) -> str:
    """Normalize invoice number per Stage 0 §7.2: uppercase, strip all whitespace, keep '-', '/', leading zeros."""
    if raw is None:
        raise ValueError("Invoice number cannot be None.")
    normalized = re.sub(r"\s+", "", raw.strip().upper())
    if not normalized:
        raise ValueError("Invoice number cannot be empty after normalization.")
    return normalized


def _validate_money_non_negative(v: Any) -> Decimal:
    return quantize_currency(parse_decimal(v, field_name="money", allow_negative=False), allow_negative=False)


def _validate_money_signed(v: Any) -> Decimal:
    return quantize_currency(parse_decimal(v, field_name="signed_money", allow_negative=True), allow_negative=True)


def _validate_qty(v: Any) -> Decimal:
    return quantize_qty_or_price(
        parse_decimal(v, field_name="qty", allow_negative=False, allow_zero=False),
        field_name="qty",
        max_value=MAX_QUANTITY,
        allow_zero=False,
    )


def _validate_unit_price(v: Any) -> Decimal:
    return quantize_qty_or_price(
        parse_decimal(v, field_name="unit_price", allow_negative=False, allow_zero=True),
        field_name="unit_price",
        max_value=MAX_UNIT_PRICE,
        allow_zero=True,
    )


def _validate_gst_rate(v: Any) -> Decimal:
    dec = parse_decimal(
        v,
        field_name="gst_rate",
        allow_negative=False,
        min_value=MIN_GST_RATE,
        max_value=MAX_GST_RATE,
    )
    with localcontext() as ctx:
        ctx.prec = INTERMEDIATE_PRECISION
        return dec.quantize(GST_RATE_QUANTUM, rounding=ROUND_HALF_UP)


# Reusable Pydantic DTO types: validate strict Decimal & serialize as decimal strings in JSON
MoneyDecimal = Annotated[
    Decimal,
    BeforeValidator(_validate_money_non_negative),
    PlainSerializer(lambda v: f"{v:.2f}", return_type=str, when_used="json"),
]

SignedMoneyDecimal = Annotated[
    Decimal,
    BeforeValidator(_validate_money_signed),
    PlainSerializer(lambda v: f"{v:.2f}", return_type=str, when_used="json"),
]

QtyDecimal = Annotated[
    Decimal,
    BeforeValidator(_validate_qty),
    PlainSerializer(lambda v: f"{v:.4f}", return_type=str, when_used="json"),
]

UnitPriceDecimal = Annotated[
    Decimal,
    BeforeValidator(_validate_unit_price),
    PlainSerializer(lambda v: f"{v:.4f}", return_type=str, when_used="json"),
]

GstRateDecimal = Annotated[
    Decimal,
    BeforeValidator(_validate_gst_rate),
    AfterValidator(lambda v: v),
    PlainSerializer(lambda v: f"{v:.2f}", return_type=str, when_used="json"),
]
