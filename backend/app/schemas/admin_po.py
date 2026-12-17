"""Pydantic schemas for Admin Vendor and Purchase Order management (/api/v1/admin/*)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.decimal_utils import (
    GstRateDecimal,
    MoneyDecimal,
    QtyDecimal,
    UnitPriceDecimal,
)
from app.matching.gst_rules import GSTIN_FORMAT_RE, VALID_GST_STATE_CODES
from app.schemas.receiver import GrnDetailDto

HSN_SAC_RE = re.compile(r"^[0-9]{4,8}$")


class VendorSummaryDto(BaseModel):
    id: int
    name: str
    gstin: str
    state_name: str
    state_code: str
    is_active: bool
    created_at: datetime


class VendorListResponse(BaseModel):
    items: list[VendorSummaryDto]
    total: int


class CreateVendorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=200)
    gstin: str = Field(..., min_length=15, max_length=15)
    state_name: str = Field(..., min_length=2, max_length=60)
    state_code: str = Field(..., min_length=2, max_length=2)

    @field_validator("name", "state_name")
    @classmethod
    def clean_text(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if len(cleaned) < 2:
            raise ValueError("Value must contain at least 2 characters.")
        return cleaned

    @field_validator("gstin")
    @classmethod
    def clean_gstin(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not GSTIN_FORMAT_RE.fullmatch(cleaned):
            raise ValueError(
                "GSTIN must be a valid 15-character Indian GSTIN (e.g., 27AABCK1234L1Z9)."
            )
        if cleaned[:2] not in VALID_GST_STATE_CODES:
            raise ValueError(f"GSTIN state prefix '{cleaned[:2]}' is not a supported Indian GST state code.")
        return cleaned

    @field_validator("state_code")
    @classmethod
    def clean_state_code(cls, v: str) -> str:
        cleaned = v.strip()
        if cleaned not in VALID_GST_STATE_CODES:
            raise ValueError(f"State code '{cleaned}' is not a supported Indian GST state code.")
        return cleaned

    @model_validator(mode="after")
    def validate_gstin_state_match(self) -> "CreateVendorRequest":
        if self.gstin[:2] != self.state_code:
            raise ValueError(
                f"GSTIN state prefix '{self.gstin[:2]}' must match selected state code '{self.state_code}'."
            )
        return self


class AdminPoLineCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_code: Optional[str] = Field(default=None, max_length=60)
    item_name: str = Field(..., min_length=2, max_length=255)
    hsn_code: str = Field(..., min_length=4, max_length=8)
    qty_ordered: QtyDecimal
    unit_price: UnitPriceDecimal
    gst_rate: GstRateDecimal

    @field_validator("item_code")
    @classmethod
    def clean_item_code(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().upper()
        return cleaned or None

    @field_validator("item_name")
    @classmethod
    def clean_item_name(cls, v: str) -> str:
        cleaned = " ".join(v.strip().split())
        if len(cleaned) < 2:
            raise ValueError("Item description must be at least 2 characters.")
        return cleaned

    @field_validator("hsn_code")
    @classmethod
    def clean_hsn(cls, v: str) -> str:
        cleaned = v.strip()
        if not HSN_SAC_RE.fullmatch(cleaned):
            raise ValueError("HSN/SAC code must be 4 to 8 numeric digits.")
        return cleaned


class AdminPoCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    po_number: str = Field(..., min_length=2, max_length=40)
    vendor_id: int = Field(..., ge=1)
    po_date: date
    expected_delivery_date: Optional[date] = None
    bill_to_state_code: str = Field(default="36", min_length=2, max_length=2)
    ship_to_state_code: str = Field(default="36", min_length=2, max_length=2)
    assigned_receiver_id: Optional[int] = Field(default=None, ge=1)
    lines: list[AdminPoLineCreateRequest] = Field(..., min_length=1, max_length=100)

    @field_validator("po_number")
    @classmethod
    def clean_po_number(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("PO number must be at least 2 characters.")
        return cleaned

    @field_validator("bill_to_state_code", "ship_to_state_code")
    @classmethod
    def validate_state_code(cls, v: str) -> str:
        cleaned = v.strip()
        if cleaned not in VALID_GST_STATE_CODES:
            raise ValueError(f"State code '{cleaned}' is not a valid Indian GST state code.")
        return cleaned

    @model_validator(mode="after")
    def validate_dates(self) -> "AdminPoCreateRequest":
        if self.expected_delivery_date is not None and self.expected_delivery_date < self.po_date:
            raise ValueError("Expected delivery date cannot be earlier than PO date.")
        return self


class AdminAssignReceiverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assigned_receiver_id: Optional[int] = Field(default=None, ge=1)


class AdminPoStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["open", "partially_billed", "closed", "cancelled"]


class AdminPoLineDto(BaseModel):
    id: int
    line_no: int
    item_code: Optional[str] = None
    item_name: str
    hsn_code: str
    qty_ordered: QtyDecimal
    unit_price: UnitPriceDecimal
    gst_rate: GstRateDecimal
    taxable_amount: MoneyDecimal
    gst_amount: MoneyDecimal
    line_total: MoneyDecimal
    prior_received_qty: str
    prior_accepted_qty: str
    prior_rejected_qty: str
    remaining_qty: str


class AdminPoSummaryDto(BaseModel):
    id: int
    po_number: str
    vendor_id: int
    supplier_name: str
    supplier_gstin: str
    po_date: date
    expected_delivery_date: Optional[date] = None
    bill_to_state_code: str
    ship_to_state_code: str
    status: str
    delivery_status: str
    assigned_receiver_id: Optional[int] = None
    assigned_receiver_username: Optional[str] = None
    assigned_receiver_full_name: Optional[str] = None
    line_count: int
    ordered_items_summary: str
    total_before_gst: MoneyDecimal
    total_gst_amount: MoneyDecimal
    total_po_value: MoneyDecimal
    total_ordered_qty: str
    total_received_qty: str
    total_accepted_qty: str
    total_rejected_qty: str
    total_remaining_qty: str
    grn_count: int
    created_at: datetime


class AdminPoListResponse(BaseModel):
    items: list[AdminPoSummaryDto]
    total: int


class AdminPoDetailResponse(BaseModel):
    po: AdminPoSummaryDto
    lines: list[AdminPoLineDto]
    grns: list[GrnDetailDto]
