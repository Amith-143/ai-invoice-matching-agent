"""Pydantic schemas for Goods Receiver Purchase Order tracking and GRN submission."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.decimal_utils import MAX_QUANTITY, parse_decimal, quantize_qty_or_price


class ReceiverPoLineSummary(BaseModel):
    id: int
    line_no: int
    item_code: Optional[str] = None
    item_name: str
    hsn_code: str
    qty_ordered: Decimal
    prior_received_qty: Decimal
    prior_accepted_qty: Decimal
    prior_rejected_qty: Decimal
    remaining_qty: Decimal
    unit_price: Decimal
    gst_rate: Decimal


class ReceiverPoSummary(BaseModel):
    id: int
    po_number: str
    vendor_id: int
    supplier_name: str
    supplier_gstin: str
    po_date: date
    expected_delivery_date: Optional[date] = None
    status: str
    delivery_status: str = "pending"
    assigned_receiver_id: Optional[int] = None
    line_count: int
    ordered_items_summary: str = ""
    total_ordered_qty: Decimal
    total_received_qty: Decimal = Decimal("0.0000")
    total_accepted_qty: Decimal
    total_rejected_qty: Decimal = Decimal("0.0000")
    total_remaining_qty: Decimal
    grn_count: int


class ReceiverPoListResponse(BaseModel):
    items: list[ReceiverPoSummary]
    total: int


class GrnLineDto(BaseModel):
    id: int
    po_line_id: Optional[int] = None
    item_code: Optional[str] = None
    item_name: str
    ordered_qty: Optional[Decimal] = None
    qty_received: Decimal
    qty_accepted: Decimal
    qty_rejected: Decimal
    remarks: Optional[str] = None


class GrnDetailDto(BaseModel):
    id: int
    grn_number: str
    po_id: int
    po_number: str
    supplier_name: str
    supplier_gstin: str
    received_date: date
    received_by: Optional[int] = None
    receiver_username: Optional[str] = None
    receiver_full_name: Optional[str] = None
    remarks: Optional[str] = None
    total_received_qty: Decimal = Decimal("0.0000")
    total_accepted_qty: Decimal = Decimal("0.0000")
    total_rejected_qty: Decimal = Decimal("0.0000")
    status: str = "Accepted"
    created_at: datetime
    lines: list[GrnLineDto]


class GrnListResponse(BaseModel):
    items: list[GrnDetailDto]
    total: int


class ReceiverPoDetailResponse(BaseModel):
    po: ReceiverPoSummary
    lines: list[ReceiverPoLineSummary]
    grns: list[GrnDetailDto]


class GrnLineCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    po_line_id: int = Field(..., ge=1)
    qty_received: Decimal
    qty_accepted: Decimal
    qty_rejected: Decimal = Field(default=Decimal("0.0000"))
    remarks: Optional[str] = Field(default=None, max_length=255)

    @field_validator("qty_received", mode="before")
    @classmethod
    def validate_qty_received(cls, v: object) -> Decimal:
        dec = parse_decimal(v, field_name="qty_received", allow_negative=False, allow_zero=False)
        return quantize_qty_or_price(dec, field_name="qty_received", max_value=MAX_QUANTITY, allow_zero=False)

    @field_validator("qty_accepted", "qty_rejected", mode="before")
    @classmethod
    def validate_non_neg_qty(cls, v: object) -> Decimal:
        dec = parse_decimal(v, field_name="qty", allow_negative=False, allow_zero=True)
        return quantize_qty_or_price(dec, field_name="qty", max_value=MAX_QUANTITY, allow_zero=True)

    @field_validator("remarks")
    @classmethod
    def clean_remarks(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_quantities(self) -> "GrnLineCreateRequest":
        if self.qty_accepted > self.qty_received:
            raise ValueError("Accepted quantity cannot exceed physically received quantity.")
        if self.qty_accepted + self.qty_rejected != self.qty_received:
            raise ValueError(
                "Accepted plus rejected/damaged quantity must equal physically received quantity."
            )
        return self


class CreateGrnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    po_id: int = Field(..., ge=1)
    grn_number: Optional[str] = Field(default=None, max_length=40)
    received_date: date
    remarks: Optional[str] = Field(default=None, max_length=255)
    lines: list[GrnLineCreateRequest] = Field(..., min_length=1)

    @field_validator("grn_number")
    @classmethod
    def clean_grn_number(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().upper()
        return cleaned or None

    @field_validator("remarks")
    @classmethod
    def clean_header_remarks(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None
