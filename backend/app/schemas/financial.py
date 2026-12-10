"""Decimal-safe financial DTOs demonstrating exact boundary validation and string serialization."""

from __future__ import annotations

from pydantic import BaseModel, model_validator

from app.core.decimal_utils import (
    GstRateDecimal,
    MoneyDecimal,
    QtyDecimal,
    SignedMoneyDecimal,
    UnitPriceDecimal,
    compute_gst_amount,
    compute_line_amount,
)


class MonetaryLineInput(BaseModel):
    qty: QtyDecimal
    unit_price: UnitPriceDecimal
    gst_rate: GstRateDecimal

    @model_validator(mode="after")
    def validate_computed_bounds(self) -> "MonetaryLineInput":
        """Ensure qty * unit_price and GST do not overflow DECIMAL(14,2)."""
        line_taxable = compute_line_amount(self.qty, self.unit_price)
        _ = compute_gst_amount(line_taxable, self.gst_rate)
        return self


class FinancialSummaryDto(BaseModel):
    taxable_value: MoneyDecimal
    cgst_amount: MoneyDecimal
    sgst_amount: MoneyDecimal
    igst_amount: MoneyDecimal
    round_off_amount: SignedMoneyDecimal
    grand_total: MoneyDecimal
