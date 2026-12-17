"""Vendor, date-effective HSN rate, Purchase Order, and Delivery Note ORM models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CHAR,
    CheckConstraint,
    Date,
    DECIMAL,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now

PO_STATUS_ENUM = ("open", "partially_billed", "closed", "cancelled")
PO_DELIVERY_STATUS_ENUM = ("pending", "partially_received", "completed")


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    gstin: Mapped[str] = mapped_column(CHAR(15), nullable=False)
    state_name: Mapped[str] = mapped_column(String(60), nullable=False)
    state_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), nullable=False, default=utc_now, onupdate=utc_now
    )

    purchase_orders: Mapped[list["PurchaseOrder"]] = relationship(back_populates="vendor")

    __table_args__ = (
        UniqueConstraint("gstin", name="uq_vendors_gstin"),
        Index("ix_vendors_name", "name"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class HsnRate(Base):
    __tablename__ = "hsn_rates"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(DECIMAL(5, 2), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    __table_args__ = (
        UniqueConstraint("hsn_code", "effective_from", name="uq_hsn_rates_code_from"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="effective_window",
        ),
        CheckConstraint("gst_rate >= 0.00 AND gst_rate <= 100.00", name="gst_rate_range"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    po_number: Mapped[str] = mapped_column(String(40), nullable=False)
    vendor_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("vendors.id"), nullable=False
    )
    po_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_delivery_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    total_before_gst: Mapped[Decimal] = mapped_column(DECIMAL(14, 2), nullable=False)
    bill_to_state_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    ship_to_state_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*PO_STATUS_ENUM, name="po_status_enum"), nullable=False, default="open"
    )
    delivery_status: Mapped[str] = mapped_column(
        Enum(*PO_DELIVERY_STATUS_ENUM, name="po_delivery_status_enum"),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    assigned_receiver_id: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    vendor: Mapped["Vendor"] = relationship(back_populates="purchase_orders")
    lines: Mapped[list["PoLine"]] = relationship(back_populates="purchase_order")
    delivery_notes: Mapped[list["DeliveryNote"]] = relationship(back_populates="purchase_order")

    __table_args__ = (
        UniqueConstraint("po_number", name="uq_purchase_orders_po_number"),
        Index("ix_purchase_orders_vendor_id", "vendor_id"),
        Index("ix_purchase_orders_assigned_receiver_id", "assigned_receiver_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class PoLine(Base):
    __tablename__ = "po_lines"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(INTEGER(unsigned=True), nullable=False)
    item_code: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    item_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False)
    qty_ordered: Mapped[Decimal] = mapped_column(DECIMAL(14, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(DECIMAL(14, 4), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(DECIMAL(5, 2), nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="lines")

    __table_args__ = (
        UniqueConstraint("po_id", "line_no", name="uq_po_lines_po_line_no"),
        Index("ix_po_lines_item_code", "item_code"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class DeliveryNote(Base):
    __tablename__ = "delivery_notes"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("purchase_orders.id"), nullable=False
    )
    dn_number: Mapped[str] = mapped_column(String(40), nullable=False)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    received_by: Mapped[Optional[int]] = mapped_column(
        BIGINT(unsigned=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    remarks: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False, default=utc_now)

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="delivery_notes")
    lines: Mapped[list["DnLine"]] = relationship(back_populates="delivery_note")

    __table_args__ = (
        UniqueConstraint("dn_number", name="uq_delivery_notes_dn_number"),
        Index("ix_delivery_notes_po_id", "po_id"),
        Index("ix_delivery_notes_received_by", "received_by"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )


class DnLine(Base):
    __tablename__ = "dn_lines"

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    dn_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("delivery_notes.id", ondelete="CASCADE"), nullable=False
    )
    po_line_id: Mapped[Optional[int]] = mapped_column(
        INTEGER(unsigned=True), ForeignKey("po_lines.id", ondelete="SET NULL"), nullable=True
    )
    item_code: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    item_name: Mapped[str] = mapped_column(String(255), nullable=False)
    qty_received: Mapped[Decimal] = mapped_column(DECIMAL(14, 4), nullable=False)
    qty_accepted: Mapped[Decimal] = mapped_column(DECIMAL(14, 4), nullable=False)
    qty_rejected: Mapped[Decimal] = mapped_column(
        DECIMAL(14, 4), nullable=False, default=Decimal("0.0000"), server_default="0.0000"
    )
    remarks: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    delivery_note: Mapped["DeliveryNote"] = relationship(back_populates="lines")

    __table_args__ = (
        CheckConstraint("qty_received >= 0.0000", name="qty_received_non_negative"),
        CheckConstraint("qty_accepted >= 0.0000", name="qty_accepted_non_negative"),
        CheckConstraint("qty_rejected >= 0.0000", name="qty_rejected_non_negative"),
        CheckConstraint("qty_accepted <= qty_received", name="accepted_lte_received"),
        Index("ix_dn_lines_dn_id", "dn_id"),
        Index("ix_dn_lines_po_line_id", "po_line_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )
