"""Comprehensive offline unit tests for Stage 3 deterministic matching rules and S01-S07 scenarios."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.decimal_utils import compute_gst_amount, compute_line_amount
from app.matching.contracts import (
    BuyerContext,
    DeliveryNoteSnapshot,
    DnLineSnapshot,
    ExistingInvoiceSnapshot,
    HsnRateSnapshot,
    InvoiceLineInput,
    InvoiceMatchInput,
    PoLineSnapshot,
    PriorBilledLineSnapshot,
    PurchaseOrderSnapshot,
    ToleranceConfig,
    VendorSnapshot,
)
from app.matching.engine import evaluate_invoice_matching

BUYER = BuyerContext(
    name="Deccan Retail Pvt Ltd",
    gstin="36AADCD4821K1ZN",
    state_name="Telangana",
    state_code="36",
)

V1 = VendorSnapshot(1, "Sri Balaji Packaging Industries", "36ABBFS7731M1ZR", "Telangana", "36")
V2 = VendorSnapshot(2, "Konkan Steel & Hardware Traders", "27AAKFK2290Q1ZN", "Maharashtra", "27")
V3 = VendorSnapshot(3, "Namma Office Supplies LLP", "29AAJFN5512H1Z5", "Karnataka", "29")

DEFAULT_HSN = (
    HsnRateSnapshot("4819", "Corrugated cartons / boxes", Decimal("18.00"), date(2025, 1, 1), None),
    HsnRateSnapshot("3923", "Plastic packing material", Decimal("18.00"), date(2025, 1, 1), None),
    HsnRateSnapshot("7318", "Steel bolts / nuts / screws", Decimal("18.00"), date(2025, 1, 1), None),
    HsnRateSnapshot("7326", "Steel storage racks", Decimal("18.00"), date(2025, 1, 1), None),
    HsnRateSnapshot("4802", "A4 copier paper", Decimal("12.00"), date(2025, 1, 1), None),
    HsnRateSnapshot("9608", "Ball point pens", Decimal("18.00"), date(2025, 1, 1), None),
    HsnRateSnapshot("8472", "Staplers / office machines", Decimal("18.00"), date(2025, 1, 1), None),
)


def _line(
    line_no: int,
    name: str,
    hsn: str,
    qty: str,
    price: str,
    rate: str,
    *,
    code: str | None = None,
) -> InvoiceLineInput:
    q = Decimal(qty)
    p = Decimal(price)
    r = Decimal(rate)
    taxable = compute_line_amount(q, p)
    tax = compute_gst_amount(taxable, r)
    return InvoiceLineInput(
        line_no=line_no,
        line_type="ITEM",
        item_code=code,
        item_name=name,
        hsn_code=hsn,
        qty=q,
        unit_price=p,
        gst_rate=r,
        taxable_amount=taxable,
        tax_amount=tax,
        line_total=taxable + tax,
    )


def _s01_po_and_dn() -> tuple[PurchaseOrderSnapshot, tuple[DeliveryNoteSnapshot, ...]]:
    po = PurchaseOrderSnapshot(
        id=1,
        po_number="PO-2026-1001",
        vendor_id=1,
        po_date=date(2026, 11, 2),
        total_before_gst=Decimal("137500.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(1, 1, None, "Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("1000"), Decimal("42.50"), Decimal("18.00")),
            PoLineSnapshot(2, 2, None, "Corrugated Box 3-Ply 12x10x8 in", "4819", Decimal("2000"), Decimal("18.75"), Decimal("18.00")),
            PoLineSnapshot(3, 3, None, "Bubble Wrap Roll 1m x 100m", "3923", Decimal("50"), Decimal("1150.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=1,
        po_id=1,
        dn_number="DN-SBP-5521",
        received_date=date(2026, 11, 8),
        lines=(
            DnLineSnapshot(1, 1, None, "Corrugated Box 5-Ply 18x12x12 in", Decimal("1000"), Decimal("1000")),
            DnLineSnapshot(2, 2, None, "Corrugated Box 3-Ply 12x10x8 in", Decimal("2000"), Decimal("2000")),
            DnLineSnapshot(3, 3, None, "Bubble Wrap Roll 1m x 100m", Decimal("50"), Decimal("50")),
        ),
    )
    return po, (dn,)


def _s01_invoice() -> InvoiceMatchInput:
    return InvoiceMatchInput(
        file_sha256="1" * 64,
        invoice_number_raw="SBP/26-27/0417",
        invoice_date=date(2026, 11, 8),
        po_ref_raw="PO-2026-1001",
        supplier_name_raw=V1.name,
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)",
        tax_type="CGST+SGST",
        taxable_value=Decimal("137500.00"),
        cgst_amount=Decimal("12375.00"),
        sgst_amount=Decimal("12375.00"),
        igst_amount=Decimal("0.00"),
        grand_total=Decimal("162250.00"),
        lines=(
            _line(1, "Corrugated Box 5-Ply 18x12x12 in", "4819", "1000", "42.50", "18"),
            _line(2, "Corrugated Box 3-Ply 12x10x8 in", "4819", "2000", "18.75", "18"),
            _line(3, "Bubble Wrap Roll 1m x 100m", "3923", "50", "1150.00", "18"),
        ),
    )


def test_s01_clean_three_way_match() -> None:
    po, dns = _s01_po_and_dn()
    res = evaluate_invoice_matching(
        invoice=_s01_invoice(),
        vendor=V1,
        po=po,
        delivery_notes=dns,
        hsn_rates=DEFAULT_HSN,
        existing_invoices=(),
        config=ToleranceConfig(),
        buyer=BUYER,
    )
    assert res.primary_status == "Matched"
    assert res.matching_run_status == "Matched"
    assert res.is_preliminary is False
    assert res.normalized_invoice_number == "SBP/26-27/0417"
    assert res.findings == ()


def test_s02_price_variance_outside_tolerance_is_only_overridable_blocker() -> None:
    po = PurchaseOrderSnapshot(
        id=2,
        po_number="PO-2026-1002",
        vendor_id=3,
        po_date=date(2026, 11, 3),
        total_before_gst=Decimal("136600.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(10, 1, None, "A4 Copier Paper 75 GSM (Ream of 500)", "4802", Decimal("400"), Decimal("265.00"), Decimal("12.00")),
            PoLineSnapshot(11, 2, None, "Ball Pen Blue (Box of 50)", "9608", Decimal("60"), Decimal("310.00"), Decimal("18.00")),
            PoLineSnapshot(12, 3, None, "Heavy Duty Stapler 24/6", "8472", Decimal("25"), Decimal("480.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=2,
        po_id=2,
        dn_number="DN-NOS-0932",
        received_date=date(2026, 11, 10),
        lines=(
            DnLineSnapshot(10, 10, None, "A4 Copier Paper 75 GSM (Ream of 500)", Decimal("400"), Decimal("400")),
            DnLineSnapshot(11, 11, None, "Ball Pen Blue (Box of 50)", Decimal("60"), Decimal("60")),
            DnLineSnapshot(12, 12, None, "Heavy Duty Stapler 24/6", Decimal("25"), Decimal("25")),
        ),
    )
    inv = InvoiceMatchInput(
        file_sha256="2" * 64,
        invoice_number_raw="NOS-INV-2611-088",
        invoice_date=date(2026, 11, 10),
        po_ref_raw="PO-2026-1002",
        supplier_gstin_raw=V3.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)",
        tax_type="IGST",
        taxable_value=Decimal("146200.00"),
        igst_amount=Decimal("19380.00"),
        grand_total=Decimal("165580.00"),
        lines=(
            _line(1, "A4 Copier Paper 75 GSM (Ream of 500)", "4802", "400", "289.00", "12"),
            _line(2, "Ball Pen Blue (Box of 50)", "9608", "60", "310.00", "18"),
            _line(3, "Heavy Duty Stapler 24/6", "8472", "25", "480.00", "18"),
        ),
    )
    res = evaluate_invoice_matching(
        invoice=inv,
        vendor=V3,
        po=po,
        delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN,
        existing_invoices=(),
        config=ToleranceConfig(),
        buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    pv = [f for f in res.findings if f.finding_code == "PRICE_VARIANCE"]
    assert len(pv) == 1
    assert pv[0].severity == "Blocker"
    assert pv[0].is_overridable is True
    assert pv[0].amount_impact == Decimal("10752.00")


def test_price_within_percentage_and_floor_tolerance_passes() -> None:
    po, dns = _s01_po_and_dn()
    # Bubble Wrap Roll PO price 1150 -> 1% tol = 11.50. Billing 1155.00 (+5.00 <= 11.50) passes!
    inv = InvoiceMatchInput(
        file_sha256="9" * 64,
        invoice_number_raw="SBP/26-27/0999",
        invoice_date=date(2026, 11, 8),
        po_ref_raw="PO-2026-1001",
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="CGST+SGST",
        taxable_value=Decimal("137750.00"),
        cgst_amount=Decimal("12397.50"),
        sgst_amount=Decimal("12397.50"),
        grand_total=Decimal("162545.00"),
        lines=(
            _line(1, "Corrugated Box 5-Ply 18x12x12 in", "4819", "1000", "42.50", "18"),
            _line(2, "Corrugated Box 3-Ply 12x10x8 in", "4819", "2000", "18.75", "18"),
            _line(3, "Bubble Wrap Roll 1m x 100m", "3923", "50", "1155.00", "18"),
        ),
    )
    res = evaluate_invoice_matching(
        invoice=inv, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Matched"
    assert any(f.finding_code == "PRICE_WITHIN_TOLERANCE" and f.severity == "Info" for f in res.findings)


def test_s03_quantity_exceeds_grn_non_overridable_blocker() -> None:
    po = PurchaseOrderSnapshot(
        id=3,
        po_number="PO-2026-1003",
        vendor_id=2,
        po_date=date(2026, 11, 4),
        total_before_gst=Decimal("391500.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(20, 1, None, "Steel Hex Bolt M10 x 50mm (Pack of 100)", "7318", Decimal("500"), Decimal("395.00"), Decimal("18.00")),
            PoLineSnapshot(21, 2, None, "Slotted Angle Storage Rack 6ft 5-Shelf", "7326", Decimal("40"), Decimal("4850.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=3,
        po_id=3,
        dn_number="DN-KST-7710",
        received_date=date(2026, 11, 12),
        lines=(
            DnLineSnapshot(20, 20, None, "Steel Hex Bolt M10 x 50mm (Pack of 100)", Decimal("450"), Decimal("450")),
            DnLineSnapshot(21, 21, None, "Slotted Angle Storage Rack 6ft 5-Shelf", Decimal("40"), Decimal("40")),
        ),
    )
    inv = InvoiceMatchInput(
        file_sha256="3" * 64,
        invoice_number_raw="KST/2026/1189",
        invoice_date=date(2026, 11, 12),
        po_ref_raw="PO-2026-1003",
        supplier_gstin_raw=V2.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)",
        tax_type="IGST",
        taxable_value=Decimal("391500.00"),
        igst_amount=Decimal("70470.00"),
        grand_total=Decimal("461970.00"),
        lines=(
            _line(1, "Steel Hex Bolt M10 x 50mm (Pack of 100)", "7318", "500", "395.00", "18"),
            _line(2, "Slotted Angle Storage Rack 6ft 5-Shelf", "7326", "40", "4850.00", "18"),
        ),
    )
    res = evaluate_invoice_matching(
        invoice=inv, vendor=V2, po=po, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    qf = [f for f in res.findings if f.finding_code == "CUMULATIVE_QTY_EXCEEDED"]
    assert len(qf) == 1
    assert qf[0].severity == "Blocker"
    assert qf[0].is_overridable is False
    assert qf[0].amount_impact == Decimal("23305.00")


def test_cumulative_billing_counts_only_approved_excludes_rejected_and_duplicate() -> None:
    po, dns = _s01_po_and_dn()
    # Line 1 ordered=1000, accepted=1000.
    # Approved prior billed 700, Rejected prior billed 500 (ignored!), Duplicate prior billed 400 (ignored!)
    prior = (
        ExistingInvoiceSnapshot(
            id=101, file_sha256="a" * 64, vendor_id=1, invoice_number_raw="SBP-OLD-1",
            normalized_invoice_number="SBP-OLD-1", invoice_date=date(2026, 11, 5),
            grand_total=Decimal("100.00"), status="Approved", po_id=1,
            billed_lines=(PriorBilledLineSnapshot(1, None, "Corrugated Box 5-Ply 18x12x12 in", Decimal("700")),),
        ),
        ExistingInvoiceSnapshot(
            id=102, file_sha256="b" * 64, vendor_id=1, invoice_number_raw="SBP-OLD-2",
            normalized_invoice_number="SBP-OLD-2", invoice_date=date(2026, 11, 5),
            grand_total=Decimal("100.00"), status="Rejected", po_id=1,
            billed_lines=(PriorBilledLineSnapshot(1, None, "Corrugated Box 5-Ply 18x12x12 in", Decimal("500")),),
        ),
        ExistingInvoiceSnapshot(
            id=103, file_sha256="c" * 64, vendor_id=1, invoice_number_raw="SBP-OLD-3",
            normalized_invoice_number="SBP-OLD-3", invoice_date=date(2026, 11, 5),
            grand_total=Decimal("100.00"), status="Duplicate", po_id=1,
            billed_lines=(PriorBilledLineSnapshot(1, None, "Corrugated Box 5-Ply 18x12x12 in", Decimal("400")),),
        ),
    )

    # Current invoice bills 300 -> 700 + 300 = 1000 <= 1000 -> Matched!
    inv_ok = InvoiceMatchInput(
        file_sha256="d" * 64,
        invoice_number_raw="SBP-NEW-1",
        invoice_date=date(2026, 11, 9),
        po_ref_raw="PO-2026-1001",
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="CGST+SGST",
        taxable_value=Decimal("12750.00"),
        cgst_amount=Decimal("1147.50"),
        sgst_amount=Decimal("1147.50"),
        grand_total=Decimal("15045.00"),
        lines=(_line(1, "Corrugated Box 5-Ply 18x12x12 in", "4819", "300", "42.50", "18"),),
    )
    ok_res = evaluate_invoice_matching(
        invoice=inv_ok, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=prior, config=ToleranceConfig(), buyer=BUYER,
    )
    assert ok_res.primary_status == "Matched"

    # Current invoice bills 350 -> 700 + 350 = 1050 > 1000 -> CUMULATIVE_QTY_EXCEEDED!
    inv_over = InvoiceMatchInput(
        file_sha256="e" * 64,
        invoice_number_raw="SBP-NEW-2",
        invoice_date=date(2026, 11, 9),
        po_ref_raw="PO-2026-1001",
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="CGST+SGST",
        taxable_value=Decimal("14875.00"),
        cgst_amount=Decimal("1338.75"),
        sgst_amount=Decimal("1338.75"),
        grand_total=Decimal("17552.50"),
        lines=(_line(1, "Corrugated Box 5-Ply 18x12x12 in", "4819", "350", "42.50", "18"),),
    )
    over_res = evaluate_invoice_matching(
        invoice=inv_over, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=prior, config=ToleranceConfig(), buyer=BUYER,
    )
    assert over_res.primary_status == "Flagged"
    assert any(f.finding_code == "CUMULATIVE_QTY_EXCEEDED" and not f.is_overridable for f in over_res.findings)


def test_underbilling_is_informational_not_a_blocker() -> None:
    po, dns = _s01_po_and_dn()
    inv = InvoiceMatchInput(
        file_sha256="f" * 64,
        invoice_number_raw="SBP-PART-1",
        invoice_date=date(2026, 11, 9),
        po_ref_raw="PO-2026-1001",
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="CGST+SGST",
        taxable_value=Decimal("21250.00"),
        cgst_amount=Decimal("1912.50"),
        sgst_amount=Decimal("1912.50"),
        grand_total=Decimal("25075.00"),
        lines=(_line(1, "Corrugated Box 5-Ply 18x12x12 in", "4819", "500", "42.50", "18"),),
    )
    res = evaluate_invoice_matching(
        invoice=inv, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Matched"
    assert any(f.finding_code == "UNDERBILLING" and f.severity == "Info" for f in res.findings)


def test_s04_preserved_exact_wrong_tax_type_and_28_percent_rate() -> None:
    po = PurchaseOrderSnapshot(
        id=4,
        po_number="PO-2026-1004",
        vendor_id=2,
        po_date=date(2026, 11, 5),
        total_before_gst=Decimal("150000.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(30, 1, None, "Steel Hex Nut M10 (Pack of 200)", "7318", Decimal("300"), Decimal("260.00"), Decimal("18.00")),
            PoLineSnapshot(31, 2, None, "Slotted Angle Storage Rack 4ft 4-Shelf", "7326", Decimal("20"), Decimal("3600.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=4,
        po_id=4,
        dn_number="DN-KST-7744",
        received_date=date(2026, 11, 14),
        lines=(
            DnLineSnapshot(30, 30, None, "Steel Hex Nut M10 (Pack of 200)", Decimal("300"), Decimal("300")),
            DnLineSnapshot(31, 31, None, "Slotted Angle Storage Rack 4ft 4-Shelf", Decimal("20"), Decimal("20")),
        ),
    )
    inv = InvoiceMatchInput(
        file_sha256="4" * 64,
        invoice_number_raw="KST/2026/1203",
        invoice_date=date(2026, 11, 14),
        po_ref_raw="PO-2026-1004",
        supplier_gstin_raw=V2.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)",
        tax_type="CGST+SGST",  # Wrong! Vendor is 27, PoS is 36 -> must be IGST
        taxable_value=Decimal("150000.00"),
        cgst_amount=Decimal("17100.00"),
        sgst_amount=Decimal("17100.00"),
        grand_total=Decimal("184200.00"),
        lines=(
            _line(1, "Steel Hex Nut M10 (Pack of 200)", "7318", "300", "260.00", "18"),
            _line(2, "Slotted Angle Storage Rack 4ft 4-Shelf", "7326", "20", "3600.00", "28"),
        ),
    )
    res = evaluate_invoice_matching(
        invoice=inv, vendor=V2, po=po, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    gst_blockers = [f for f in res.findings if f.finding_code == "GST_MISMATCH" and f.severity == "Blocker"]
    assert len(gst_blockers) == 2
    assert all(not f.is_overridable for f in gst_blockers)
    assert any(f.expected_value == "IGST" and f.actual_value == "CGST+SGST" for f in gst_blockers)
    assert any(f.expected_value == "18.00%" and f.actual_value == "28.00%" and f.amount_impact == Decimal("7200.00") for f in gst_blockers)


def test_s05_confirmed_duplicate_and_rejected_still_blocks_and_normalization() -> None:
    po, dns = _s01_po_and_dn()
    s01_prior = ExistingInvoiceSnapshot(
        id=1,
        file_sha256="1" * 64,
        vendor_id=1,
        invoice_number_raw="SBP/26-27/0417",
        normalized_invoice_number="SBP/26-27/0417",
        invoice_date=date(2026, 11, 8),
        grand_total=Decimal("162250.00"),
        status="Rejected",  # Rejected MUST still participate in confirmed duplicate checks!
        po_id=1,
    )
    inv_s05 = InvoiceMatchInput(
        file_sha256="5" * 64,  # Different PDF file bytes, same normalized business number!
        invoice_number_raw=" sbp / 26-27 / 0417 ",
        invoice_date=date(2026, 11, 15),
        po_ref_raw="PO-2026-1001",
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="CGST+SGST",
        taxable_value=Decimal("137500.00"),
        cgst_amount=Decimal("12375.00"),
        sgst_amount=Decimal("12375.00"),
        grand_total=Decimal("162250.00"),
        lines=_s01_invoice().lines,
    )
    res = evaluate_invoice_matching(
        invoice=inv_s05, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(s01_prior,), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Duplicate"
    assert res.normalized_invoice_number == "SBP/26-27/0417"
    dups = [f for f in res.findings if f.finding_code == "CONFIRMED_DUPLICATE"]
    assert len(dups) == 1
    assert dups[0].is_overridable is False

    # Invoice number with '-' instead of '/' or without leading zero is distinct -> not confirmed duplicate
    inv_distinct = InvoiceMatchInput(
        **{**inv_s05.__dict__, "invoice_number_raw": "SBP-26-27-0417", "invoice_date": date(2026, 11, 20)}
    )
    res2 = evaluate_invoice_matching(
        invoice=inv_distinct, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(s01_prior,), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res2.primary_status == "Matched"  # 12 days apart -> neither confirmed nor 7-day duplicate!


def test_seven_day_possible_duplicate_routes_to_needs_review() -> None:
    po, dns = _s01_po_and_dn()
    prior = (
        ExistingInvoiceSnapshot(
            id=1, file_sha256="a" * 64, vendor_id=1, invoice_number_raw="SBP/26-27/0417",
            normalized_invoice_number="SBP/26-27/0417", invoice_date=date(2026, 11, 8),
            grand_total=Decimal("162250.00"), status="Approved", po_id=1,
        ),
    )
    inv_7d = InvoiceMatchInput(
        **{**_s01_invoice().__dict__, "file_sha256": "b" * 64, "invoice_number_raw": "SBP/26-27/0418", "invoice_date": date(2026, 11, 15)}
    )
    res = evaluate_invoice_matching(
        invoice=inv_7d, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=prior, config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Needs Review"
    assert any(f.finding_code == "POSSIBLE_DUPLICATE" and f.severity == "Warning" for f in res.findings)


def test_s06_invalid_gstin_checksum_and_grand_total_overstated() -> None:
    po = PurchaseOrderSnapshot(
        id=6,
        po_number="PO-2026-1006",
        vendor_id=1,
        po_date=date(2026, 11, 6),
        total_before_gst=Decimal("105600.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(40, 1, None, "Stretch Film Roll 23 Micron 500mm", "3923", Decimal("120"), Decimal("640.00"), Decimal("18.00")),
            PoLineSnapshot(41, 2, None, "Corrugated Box 7-Ply 24x18x18 in", "4819", Decimal("300"), Decimal("96.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=6,
        po_id=6,
        dn_number="DN-SBP-5590",
        received_date=date(2026, 11, 16),
        lines=(
            DnLineSnapshot(40, 40, None, "Stretch Film Roll 23 Micron 500mm", Decimal("120"), Decimal("120")),
            DnLineSnapshot(41, 41, None, "Corrugated Box 7-Ply 24x18x18 in", Decimal("300"), Decimal("300")),
        ),
    )
    inv = InvoiceMatchInput(
        file_sha256="6" * 64,
        invoice_number_raw="SBP/26-27/0452",
        invoice_date=date(2026, 11, 16),
        po_ref_raw="PO-2026-1006",
        supplier_gstin_raw="36ABBFS7731M1ZX",  # Invalid check char
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)",
        tax_type="CGST+SGST",
        taxable_value=Decimal("105600.00"),
        cgst_amount=Decimal("9504.00"),
        sgst_amount=Decimal("9504.00"),
        grand_total=Decimal("126408.00"),  # Overstated by +1800.00 vs 124608.00
        lines=(
            _line(1, "Stretch Film Roll 23 Micron 500mm", "3923", "120", "640.00", "18"),
            _line(2, "Corrugated Box 7-Ply 24x18x18 in", "4819", "300", "96.00", "18"),
        ),
    )
    res = evaluate_invoice_matching(
        invoice=inv, vendor=V1, po=po, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    codes = {f.finding_code for f in res.findings}
    assert {"INVALID_GSTIN", "ARITHMETIC_MISMATCH"}.issubset(codes)
    assert all(not f.is_overridable for f in res.findings if f.finding_code in ("INVALID_GSTIN", "ARITHMETIC_MISMATCH"))
    arith = [f for f in res.findings if f.finding_code == "ARITHMETIC_MISMATCH"][0]
    assert arith.amount_impact == Decimal("1800.00")


def test_s07_missing_po_and_separate_missing_grn_and_item_absent() -> None:
    # S07: PO missing
    inv_s07 = InvoiceMatchInput(
        file_sha256="7" * 64,
        invoice_number_raw="NOS-INV-2611-097",
        invoice_date=date(2026, 11, 18),
        po_ref_raw="PO-2026-1099",
        supplier_gstin_raw=V3.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="IGST",
        taxable_value=Decimal("45550.00"),
        igst_amount=Decimal("5994.00"),
        grand_total=Decimal("51544.00"),
        lines=(
            _line(1, "A4 Copier Paper 70 GSM (Ream of 500)", "4802", "150", "245.00", "12"),
            _line(2, "Whiteboard Marker Assorted (Box of 10)", "9608", "40", "220.00", "18"),
        ),
    )
    res_missing_po = evaluate_invoice_matching(
        invoice=inv_s07, vendor=V3, po=None, delivery_notes=(),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_missing_po.primary_status == "Flagged"
    mp = [f for f in res_missing_po.findings if f.finding_code == "MISSING_PO"]
    assert len(mp) == 1 and mp[0].is_overridable is False

    # Missing GRN (PO exists, delivery_notes empty)
    po, _ = _s01_po_and_dn()
    res_no_grn = evaluate_invoice_matching(
        invoice=_s01_invoice(), vendor=V1, po=po, delivery_notes=(),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_no_grn.primary_status == "Flagged"
    assert any(f.finding_code == "MISSING_GRN" and not f.is_overridable for f in res_no_grn.findings)

    # Item absent from PO vs Fuzzy candidate never auto-confirmed
    inv_extra = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "taxable_value": Decimal("142500.00"),
            "cgst_amount": Decimal("12825.00"),
            "sgst_amount": Decimal("12825.00"),
            "grand_total": Decimal("168150.00"),
            "lines": _s01_invoice().lines + (
                _line(4, "Completely Unordered Printer Toner", "8472", "1", "5000.00", "18"),
            ),
        }
    )
    res_absent = evaluate_invoice_matching(
        invoice=inv_extra, vendor=V1, po=po, delivery_notes=_s01_po_and_dn()[1],
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_absent.primary_status == "Flagged"
    assert any(f.finding_code == "ITEM_ABSENT_FROM_PO" and not f.is_overridable for f in res_absent.findings)

    # Slightly altered item name triggers fuzzy candidate -> Needs Review (NEVER confirmed!)
    inv_fuzzy = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "taxable_value": Decimal("42500.00"),
            "cgst_amount": Decimal("3825.00"),
            "sgst_amount": Decimal("3825.00"),
            "grand_total": Decimal("50150.00"),
            "lines": (_line(1, "Corrugated Box 5 Ply 18x12x12 inch", "4819", "1000", "42.50", "18"),),
        }
    )
    res_fuzzy = evaluate_invoice_matching(
        invoice=inv_fuzzy, vendor=V1, po=po, delivery_notes=_s01_po_and_dn()[1],
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_fuzzy.primary_status == "Needs Review"
    assert res_fuzzy.line_matches[0].identity_status == "FUZZY_CANDIDATE"
    assert res_fuzzy.line_matches[0].matched_po_line_id is None
    assert len(res_fuzzy.line_matches[0].candidates) >= 1


def test_hsn_effective_date_windows_missing_hsn_and_ambiguous_tax_facts() -> None:
    po, dns = _s01_po_and_dn()
    windowed_hsn = (
        HsnRateSnapshot("4819", "Corrugated old", Decimal("12.00"), date(2025, 1, 1), date(2026, 10, 31)),
        HsnRateSnapshot("4819", "Corrugated new", Decimal("18.00"), date(2026, 11, 1), None),
        HsnRateSnapshot("3923", "Plastic", Decimal("18.00"), date(2025, 1, 1), None),
    )
    res_ok = evaluate_invoice_matching(
        invoice=_s01_invoice(), vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=windowed_hsn, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_ok.primary_status == "Matched"

    # Rate changed between supply_date (Oct 31) and invoice_date (Nov 8) -> Needs Review!
    inv_span = InvoiceMatchInput(**{**_s01_invoice().__dict__, "supply_date": date(2026, 10, 31)})
    res_span = evaluate_invoice_matching(
        invoice=inv_span, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=windowed_hsn, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_span.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_TAX_FACTS" for f in res_span.findings)

    # HSN missing from master generates Warning (Matched when tax treatment clear)
    hsn_no_3923 = tuple(h for h in DEFAULT_HSN if h.hsn_code != "3923")
    res_hsn_miss = evaluate_invoice_matching(
        invoice=_s01_invoice(), vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=hsn_no_3923, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_hsn_miss.primary_status == "Matched"
    assert any(f.finding_code == "HSN_MISSING" and f.severity == "Warning" for f in res_hsn_miss.findings)

    # Missing Place of Supply -> Needs Review (does NOT guess IGST/CGST)
    inv_no_pos = InvoiceMatchInput(**{**_s01_invoice().__dict__, "place_of_supply": None})
    res_no_pos = evaluate_invoice_matching(
        invoice=inv_no_pos, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_no_pos.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_TAX_FACTS" for f in res_no_pos.findings)


def test_unsupported_charges_and_status_priority_order() -> None:
    po, dns = _s01_po_and_dn()
    charge_line = InvoiceLineInput(
        line_no=4,
        line_type="ADDITIONAL_CHARGE",
        item_name="Freight & Handling Charges",
        taxable_amount=Decimal("500.00"),
        tax_amount=Decimal("90.00"),
        line_total=Decimal("590.00"),
    )
    inv_charge = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "taxable_value": Decimal("138000.00"),
            "cgst_amount": Decimal("12420.00"),
            "sgst_amount": Decimal("12420.00"),
            "grand_total": Decimal("162840.00"),
            "lines": _s01_invoice().lines + (charge_line,),
        }
    )
    res_charge = evaluate_invoice_matching(
        invoice=inv_charge, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_charge.primary_status == "Needs Review"
    assert any(f.finding_code == "UNSUPPORTED_CHARGE" for f in res_charge.findings)

    # Priority check: Needs Review + Blocker => Needs Review wins, Blocker finding preserved!
    inv_prelim_blocker = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "supplier_gstin_raw": "36ABBFS7731M1ZX",  # Blocker
            "has_ungrounded_critical_fields": True,
            "field_grounding_statuses": {"grand_total": "Failed"},
        }
    )
    res_prio = evaluate_invoice_matching(
        invoice=inv_prelim_blocker, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_prio.primary_status == "Needs Review"
    assert res_prio.is_preliminary is True
    assert any(f.finding_code == "INVALID_GSTIN" and f.severity == "Blocker" for f in res_prio.findings)
    assert any(f.finding_code == "PRELIMINARY_UNVERIFIED" for f in res_prio.findings)

    # Extraction Failed beats everything
    inv_ext_fail = InvoiceMatchInput(extraction_succeeded=False, extraction_error="Timeout")
    res_fail = evaluate_invoice_matching(
        invoice=inv_ext_fail, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_fail.primary_status == "Extraction Failed"
    assert res_fail.matching_run_status is None


def test_exact_sku_match_bill_to_ship_to_conflict_and_gstin_note() -> None:
    from app.matching.gst_rules import validate_gstin_format_and_checksum

    ok, msg = validate_gstin_format_and_checksum(V1.gstin)
    assert ok is True
    assert "active registration not verified" in msg.lower()

    po_sku = PurchaseOrderSnapshot(
        id=99,
        po_number="PO-SKU-99",
        vendor_id=2,
        po_date=date(2026, 11, 1),
        total_before_gst=Decimal("1000.00"),
        bill_to_state_code="27",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(901, 1, "SKU-BOX-01", "Corrugated Carton Standard", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
        ),
    )
    dn_sku = DeliveryNoteSnapshot(
        id=99,
        po_id=99,
        dn_number="DN-SKU-99",
        received_date=date(2026, 11, 2),
        lines=(
            DnLineSnapshot(901, 901, "SKU-BOX-01", "Corrugated Carton Standard", Decimal("10"), Decimal("10")),
        ),
    )
    inv_sku = InvoiceMatchInput(
        file_sha256="c" * 64,
        invoice_number_raw="SKU-INV-1",
        invoice_date=date(2026, 11, 2),
        po_ref_raw="PO-SKU-99",
        supplier_gstin_raw=V2.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)",
        tax_type="IGST",
        taxable_value=Decimal("1000.00"),
        igst_amount=Decimal("180.00"),
        grand_total=Decimal("1180.00"),
        lines=(
            _line(1, "Corrugated Carton Standard", "4819", "10", "100.00", "18", code="sku-box-01"),
        ),
    )
    res_ok = evaluate_invoice_matching(
        invoice=inv_sku, vendor=V2, po=po_sku, delivery_notes=(dn_sku,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_ok.primary_status == "Matched"
    assert res_ok.line_matches[0].identity_status == "EXACT_CODE"
    assert res_ok.line_matches[0].matched_po_line_id == 901

    # Conflicting bill_to != ship_to without explicit place_of_supply -> Needs Review (no blind IGST inference!)
    inv_ambig_pos = InvoiceMatchInput(**{**inv_sku.__dict__, "place_of_supply": None})
    res_ambig = evaluate_invoice_matching(
        invoice=inv_ambig_pos, vendor=V2, po=po_sku, delivery_notes=(dn_sku,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_ambig.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_TAX_FACTS" for f in res_ambig.findings)


def test_different_skus_never_fuzzy_matched_even_with_similar_names() -> None:
    po_sku = PurchaseOrderSnapshot(
        id=99, po_number="PO-SKU-DIFF", vendor_id=2, po_date=date(2026, 11, 1),
        total_before_gst=Decimal("1000.00"), bill_to_state_code="36", ship_to_state_code="36", status="open",
        lines=(
            PoLineSnapshot(901, 1, "SKU-BOX-01", "Corrugated Carton Standard", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
        ),
    )
    dn_sku = DeliveryNoteSnapshot(
        id=99, po_id=99, dn_number="DN-SKU-DIFF", received_date=date(2026, 11, 2),
        lines=(DnLineSnapshot(901, 901, "SKU-BOX-01", "Corrugated Carton Standard", Decimal("10"), Decimal("10")),),
    )
    # Invoice has identical description, but explicit different SKU 'SKU-BOX-99' -> ITEM_ABSENT_FROM_PO (Blocker)
    inv_diff = InvoiceMatchInput(
        file_sha256="1" * 64, invoice_number_raw="SKU-DIFF-1", invoice_date=date(2026, 11, 2),
        po_ref_raw="PO-SKU-DIFF", supplier_gstin_raw=V2.gstin, buyer_gstin_raw=BUYER.gstin,
        place_of_supply="Telangana (36)", tax_type="IGST",
        taxable_value=Decimal("1000.00"), igst_amount=Decimal("180.00"), grand_total=Decimal("1180.00"),
        lines=(_line(1, "Corrugated Carton Standard", "4819", "10", "100.00", "18", code="SKU-BOX-99"),),
    )
    res = evaluate_invoice_matching(
        invoice=inv_diff, vendor=V2, po=po_sku, delivery_notes=(dn_sku,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    assert res.line_matches[0].identity_status == "ABSENT"
    assert any(f.finding_code == "ITEM_ABSENT_FROM_PO" and not f.is_overridable for f in res.findings)
    assert not any(f.finding_code == "FUZZY_ITEM_CANDIDATE" for f in res.findings)


def test_ambiguous_duplicate_skus_and_names_route_to_needs_review() -> None:
    po_dup_code = PurchaseOrderSnapshot(
        id=101, po_number="PO-DUPCODE", vendor_id=1, po_date=date(2026, 11, 1),
        total_before_gst=Decimal("2000.00"), bill_to_state_code="36", ship_to_state_code="36", status="open",
        lines=(
            PoLineSnapshot(1001, 1, "DUP-SKU", "Item One", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
            PoLineSnapshot(1002, 2, "DUP-SKU", "Item One Batch 2", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=101, po_id=101, dn_number="DN-DC", received_date=date(2026, 11, 2),
        lines=(DnLineSnapshot(1001, 1001, "DUP-SKU", "Item One", Decimal("10"), Decimal("10")),),
    )
    inv = InvoiceMatchInput(
        file_sha256="2" * 64, invoice_number_raw="AMB-1", invoice_date=date(2026, 11, 2),
        po_ref_raw="PO-DUPCODE", supplier_gstin_raw=V1.gstin, buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36", tax_type="CGST+SGST",
        taxable_value=Decimal("1000.00"), cgst_amount=Decimal("90.00"), sgst_amount=Decimal("90.00"), grand_total=Decimal("1180.00"),
        lines=(_line(1, "Item One", "4819", "10", "100.00", "18", code="DUP-SKU"),),
    )
    res_code = evaluate_invoice_matching(
        invoice=inv, vendor=V1, po=po_dup_code, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_code.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_ITEM_MATCH" for f in res_code.findings)

    # Duplicate normalized names with NULL item_code
    po_dup_name = PurchaseOrderSnapshot(
        id=102, po_number="PO-DUPNAME", vendor_id=1, po_date=date(2026, 11, 1),
        total_before_gst=Decimal("2000.00"), bill_to_state_code="36", ship_to_state_code="36", status="open",
        lines=(
            PoLineSnapshot(1003, 1, None, "Corrugated Box Standard", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
            PoLineSnapshot(1004, 2, None, "Corrugated  Box  Standard ", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
        ),
    )
    inv_name = InvoiceMatchInput(**{**inv.__dict__, "po_ref_raw": "PO-DUPNAME", "lines": (_line(1, "Corrugated Box Standard", "4819", "10", "100.00", "18"),)})
    res_name = evaluate_invoice_matching(
        invoice=inv_name, vendor=V1, po=po_dup_name, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_name.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_ITEM_MATCH" for f in res_name.findings)


def test_item_hsn_and_description_mismatch_route_to_needs_review() -> None:
    po = PurchaseOrderSnapshot(
        id=103, po_number="PO-SKU-MISMATCH", vendor_id=1, po_date=date(2026, 11, 1),
        total_before_gst=Decimal("1000.00"), bill_to_state_code="36", ship_to_state_code="36", status="open",
        lines=(
            PoLineSnapshot(1005, 1, "SKU-1", "Corrugated Carton 5-Ply", "4819", Decimal("10"), Decimal("100.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=103, po_id=103, dn_number="DN-SM", received_date=date(2026, 11, 2),
        lines=(DnLineSnapshot(1005, 1005, "SKU-1", "Corrugated Carton 5-Ply", Decimal("10"), Decimal("10")),),
    )
    # SKU matches, HSN differs (3923 vs 4819)
    inv_hsn = InvoiceMatchInput(
        file_sha256="3" * 64, invoice_number_raw="HSNMIS-1", invoice_date=date(2026, 11, 2),
        po_ref_raw="PO-SKU-MISMATCH", supplier_gstin_raw=V1.gstin, buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36", tax_type="CGST+SGST",
        taxable_value=Decimal("1000.00"), cgst_amount=Decimal("90.00"), sgst_amount=Decimal("90.00"), grand_total=Decimal("1180.00"),
        lines=(_line(1, "Corrugated Carton 5-Ply", "3923", "10", "100.00", "18", code="SKU-1"),),
    )
    res_hsn = evaluate_invoice_matching(
        invoice=inv_hsn, vendor=V1, po=po, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_hsn.primary_status == "Needs Review"
    assert any(f.finding_code == "ITEM_HSN_PO_MISMATCH" for f in res_hsn.findings)

    # SKU matches, HSN matches, description completely different
    inv_desc = InvoiceMatchInput(**{**inv_hsn.__dict__, "lines": (_line(1, "Totally Unrelated Description XYZ", "4819", "10", "100.00", "18", code="SKU-1"),)})
    res_desc = evaluate_invoice_matching(
        invoice=inv_desc, vendor=V1, po=po, delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_desc.primary_status == "Needs Review"
    assert any(f.finding_code == "ITEM_DESCRIPTION_MISMATCH" for f in res_desc.findings)


def test_state_code_parsing_ignores_address_numbers_supports_ut_97_and_flags_conflicts() -> None:
    from app.matching.gst_rules import parse_place_of_supply_code, parse_state_code

    # Street/house/PIN numbers must NOT override the state name
    assert parse_state_code("Plot 27, Phase 2, Bengaluru, Karnataka, 560058") == "29"
    assert parse_state_code("Sector 18, Gurugram, Haryana") == "06"
    assert parse_state_code("Karnataka - 29") == "29"
    # UT codes 25 and 97 supported cleanly
    assert parse_state_code("Other Territory (97)") == "97"
    assert parse_state_code("97") == "97"
    assert parse_state_code("25") == "25"
    # Address with unrelated number and NO state name/code -> unresolved (None)
    assert parse_state_code("Plot 27, Phase 2, Indiranagar") is None
    # Conflicting state name and parenthesized code -> conflict -> Needs Review!
    code, conflict = parse_place_of_supply_code("Telangana (27)")
    assert code is None and conflict is True

    po, dns = _s01_po_and_dn()
    inv_conflict = InvoiceMatchInput(**{**_s01_invoice().__dict__, "place_of_supply": "Telangana (27)"})
    res_conf = evaluate_invoice_matching(
        invoice=inv_conflict, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_conf.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_TAX_FACTS" for f in res_conf.findings)


def test_missing_buyer_gstin_behavior_follows_buyer_master_config() -> None:
    po, dns = _s01_po_and_dn()
    inv_no_buyer_gstin = InvoiceMatchInput(**{**_s01_invoice().__dict__, "buyer_gstin_raw": None})

    # Configured buyer GSTIN + missing invoice buyer GSTIN -> Needs Review
    res_req = evaluate_invoice_matching(
        invoice=inv_no_buyer_gstin, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res_req.primary_status == "Needs Review"
    assert any(f.finding_code == "AMBIGUOUS_TAX_FACTS" for f in res_req.findings)

    # Buyer without configured GSTIN + missing invoice buyer GSTIN -> does not fail
    buyer_no_gstin = BuyerContext(name="Unregistered Buyer", gstin=None, state_name="Telangana", state_code="36")
    res_opt = evaluate_invoice_matching(
        invoice=inv_no_buyer_gstin, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=buyer_no_gstin,
    )
    assert res_opt.primary_status == "Matched"


def test_qty_exceeds_ordered_when_grn_accepted_above_po() -> None:
    po, _ = _s01_po_and_dn()  # Line 1 qty_ordered = 1000
    dn_over = DeliveryNoteSnapshot(
        id=1, po_id=1, dn_number="DN-OVER", received_date=date(2026, 11, 8),
        lines=(
            DnLineSnapshot(1, 1, None, "Corrugated Box 5-Ply 18x12x12 in", Decimal("1200"), Decimal("1200")),
            DnLineSnapshot(2, 2, None, "Corrugated Box 3-Ply 12x10x8 in", Decimal("2000"), Decimal("2000")),
            DnLineSnapshot(3, 3, None, "Bubble Wrap Roll 1m x 100m", Decimal("50"), Decimal("50")),
        ),
    )
    inv_over_ord = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "taxable_value": Decimal("46750.00"),
            "cgst_amount": Decimal("4207.50"),
            "sgst_amount": Decimal("4207.50"),
            "grand_total": Decimal("55165.00"),
            "lines": (_line(1, "Corrugated Box 5-Ply 18x12x12 in", "4819", "1100", "42.50", "18"),),
        }
    )
    res = evaluate_invoice_matching(
        invoice=inv_over_ord, vendor=V1, po=po, delivery_notes=(dn_over,),
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    assert any(f.finding_code == "QTY_EXCEEDS_ORDERED" and not f.is_overridable for f in res.findings)


def test_authorized_additional_charge_passes_cleanly() -> None:
    po_base, dns = _s01_po_and_dn()
    po_auth = PurchaseOrderSnapshot(
        **{**po_base.__dict__, "authorized_additional_charges": ("Freight Charges",)}
    )
    auth_charge = InvoiceLineInput(
        line_no=4,
        line_type="ADDITIONAL_CHARGE",
        item_name="Freight Charges",
        taxable_amount=Decimal("500.00"),
        tax_amount=Decimal("90.00"),
        line_total=Decimal("590.00"),
    )
    inv_auth = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "taxable_value": Decimal("138000.00"),
            "cgst_amount": Decimal("12420.00"),
            "sgst_amount": Decimal("12420.00"),
            "grand_total": Decimal("162840.00"),
            "lines": _s01_invoice().lines + (auth_charge,),
        }
    )
    res = evaluate_invoice_matching(
        invoice=inv_auth, vendor=V1, po=po_auth, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=(), config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Matched"
    assert not any(f.finding_code == "UNSUPPORTED_CHARGE" for f in res.findings)


def test_possible_duplicate_ambiguous_missing_date_or_total() -> None:
    po, dns = _s01_po_and_dn()
    prior = (
        ExistingInvoiceSnapshot(
            id=1, file_sha256="a" * 64, vendor_id=1, invoice_number_raw="SBP/26-27/0417",
            normalized_invoice_number="SBP/26-27/0417", invoice_date=date(2026, 11, 8),
            grand_total=Decimal("162250.00"), status="Approved", po_id=1,
        ),
    )
    inv_no_date = InvoiceMatchInput(
        **{**_s01_invoice().__dict__, "file_sha256": "b" * 64, "invoice_number_raw": "SBP/26-27/0419", "invoice_date": None}
    )
    res = evaluate_invoice_matching(
        invoice=inv_no_date, vendor=V1, po=po, delivery_notes=dns,
        hsn_rates=DEFAULT_HSN, existing_invoices=prior, config=ToleranceConfig(), buyer=BUYER,
    )
    assert res.primary_status == "Needs Review"
    assert any(f.finding_code == "POSSIBLE_DUPLICATE_AMBIGUOUS" for f in res.findings)


@pytest.mark.parametrize("bad_taxable", [Decimal("NaN"), Decimal("Infinity"), Decimal("-100.00")])
def test_gst_rate_mismatch_with_invalid_taxable_amount_produces_structured_findings(
    bad_taxable: Decimal,
) -> None:
    """Line having BOTH GST mismatch (28% vs 18%) and NaN/Infinity/negative taxable must not crash."""
    from app.matching.gst_rules import validate_gst_and_hsn

    po, dns = _s01_po_and_dn()
    bad_line = InvoiceLineInput(
        line_no=1,
        line_type="ITEM",
        item_name="Corrugated Box 5-Ply 18x12x12 in",
        hsn_code="4819",
        qty=Decimal("1000"),
        unit_price=Decimal("42.50"),
        gst_rate=Decimal("28.00"),  # Master rate is 18.00%
        taxable_amount=bad_taxable,
        tax_amount=Decimal("7650.00"),
        line_total=Decimal("50150.00"),
    )
    inv = InvoiceMatchInput(
        **{
            **_s01_invoice().__dict__,
            "lines": (bad_line,),
        }
    )

    # Standalone GST rule check
    gst_findings = validate_gst_and_hsn(
        invoice=inv,
        vendor=V1,
        po=po,
        buyer=BUYER,
        hsn_rates=DEFAULT_HSN,
        matched_po_lines={1: po.lines[0]},
    )
    arith = [f for f in gst_findings if f.finding_code == "ARITHMETIC_MISMATCH"]
    gst_mis = [f for f in gst_findings if f.finding_code == "GST_MISMATCH"]
    assert len(arith) == 1 and arith[0].severity == "Blocker" and arith[0].is_overridable is False
    assert len(gst_mis) == 1 and gst_mis[0].severity == "Blocker" and gst_mis[0].is_overridable is False
    assert gst_mis[0].amount_impact is None

    # End-to-end engine check
    res = evaluate_invoice_matching(
        invoice=inv,
        vendor=V1,
        po=po,
        delivery_notes=dns,
        hsn_rates=DEFAULT_HSN,
        existing_invoices=(),
        config=ToleranceConfig(),
        buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    assert any(f.finding_code == "ARITHMETIC_MISMATCH" and f.severity == "Blocker" and not f.is_overridable for f in res.findings)
    assert any(f.finding_code == "GST_MISMATCH" and f.severity == "Blocker" and not f.is_overridable for f in res.findings)


def test_engine_aggregate_overflow_routes_cleanly_to_flagged() -> None:
    """Multiple individually valid lines whose combined payable total > DECIMAL(14,2) yields Flagged."""
    po = PurchaseOrderSnapshot(
        id=200,
        po_number="PO-BIG",
        vendor_id=1,
        po_date=date(2026, 11, 1),
        total_before_gst=Decimal("900000000000.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
        lines=(
            PoLineSnapshot(2001, 1, None, "Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("1000"), Decimal("500000000.00"), Decimal("18.00")),
            PoLineSnapshot(2002, 2, None, "Corrugated Box 3-Ply 12x10x8 in", "4819", Decimal("1000"), Decimal("400000000.00"), Decimal("18.00")),
        ),
    )
    dn = DeliveryNoteSnapshot(
        id=200,
        po_id=200,
        dn_number="DN-BIG",
        received_date=date(2026, 11, 2),
        lines=(
            DnLineSnapshot(2001, 2001, None, "Corrugated Box 5-Ply 18x12x12 in", Decimal("1000"), Decimal("1000")),
            DnLineSnapshot(2002, 2002, None, "Corrugated Box 3-Ply 12x10x8 in", Decimal("1000"), Decimal("1000")),
        ),
    )
    inv = InvoiceMatchInput(
        file_sha256="9" * 64,
        invoice_number_raw="SBP-BIG-1",
        invoice_date=date(2026, 11, 2),
        po_ref_raw="PO-BIG",
        supplier_gstin_raw=V1.gstin,
        buyer_gstin_raw=BUYER.gstin,
        place_of_supply="36",
        tax_type="CGST+SGST",
        taxable_value=Decimal("900000000000.00"),
        cgst_amount=Decimal("81000000000.00"),
        sgst_amount=Decimal("81000000000.00"),
        grand_total=Decimal("999999999999.99"),
        lines=(
            InvoiceLineInput(
                line_no=1,
                item_name="Corrugated Box 5-Ply 18x12x12 in",
                hsn_code="4819",
                qty=Decimal("1000"),
                unit_price=Decimal("500000000.00"),
                gst_rate=Decimal("18.00"),
                taxable_amount=Decimal("500000000000.00"),
                tax_amount=Decimal("90000000000.00"),
                line_total=Decimal("590000000000.00"),
            ),
            InvoiceLineInput(
                line_no=2,
                item_name="Corrugated Box 3-Ply 12x10x8 in",
                hsn_code="4819",
                qty=Decimal("1000"),
                unit_price=Decimal("400000000.00"),
                gst_rate=Decimal("18.00"),
                taxable_amount=Decimal("400000000000.00"),
                tax_amount=Decimal("72000000000.00"),
                line_total=Decimal("472000000000.00"),
            ),
        ),
    )
    res = evaluate_invoice_matching(
        invoice=inv,
        vendor=V1,
        po=po,
        delivery_notes=(dn,),
        hsn_rates=DEFAULT_HSN,
        existing_invoices=(),
        config=ToleranceConfig(),
        buyer=BUYER,
    )
    assert res.primary_status == "Flagged"
    assert res.financial_summary is None
    assert any(
        f.finding_code == "ARITHMETIC_MISMATCH"
        and f.severity == "Blocker"
        and not f.is_overridable
        and "calculated_payable_total" in f.explanation
        for f in res.findings
    )
