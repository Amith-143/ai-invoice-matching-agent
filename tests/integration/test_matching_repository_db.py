"""Live MySQL 8 integration tests for Stage 3 matching repository, config snapshot, and run persistence."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.decimal_utils import compute_gst_amount, compute_line_amount
from app.db.models.audit import AuditEvent
from app.db.models.auth import SystemConfig
from app.db.models.invoices import (
    ExtractionAttempt,
    Invoice,
    InvoiceLine,
    MatchingFinding,
    MatchingRun,
    UploadedDocument,
)
from app.db.models.masters import DeliveryNote, DnLine, HsnRate, PoLine, PurchaseOrder, Vendor
from app.db.repositories.matching_repository import (
    find_existing_document_by_sha256,
    load_existing_invoice_snapshots,
    load_hsn_rate_snapshots,
    load_po_and_grn_snapshots,
    load_tolerance_config,
    load_vendor_snapshot,
    persist_matching_run,
    record_sha256_duplicate_upload_event,
)
from app.lifecycle.audit_service import verify_audit_chain
from app.matching.contracts import InvoiceLineInput, InvoiceMatchInput
from app.matching.engine import evaluate_invoice_matching

pytestmark = pytest.mark.integration


def _seed_stage3_masters(db) -> dict[str, int]:
    v1 = Vendor(
        name="Sri Balaji Packaging Industries",
        gstin="36ABBFS7731M1ZR",
        state_name="Telangana",
        state_code="36",
    )
    v2 = Vendor(
        name="Konkan Steel & Hardware Traders",
        gstin="27AAKFK2290Q1ZN",
        state_name="Maharashtra",
        state_code="27",
    )
    db.add_all([v1, v2])
    db.flush()

    db.add_all(
        [
            HsnRate(hsn_code="4819", description="Cartons", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="3923", description="Plastic wrap", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="7318", description="Steel bolts/nuts", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="7326", description="Steel storage racks", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
        ]
    )

    po1 = PurchaseOrder(
        po_number="PO-2026-1001",
        vendor_id=v1.id,
        po_date=date(2026, 11, 2),
        total_before_gst=Decimal("137500.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
    )
    po4 = PurchaseOrder(
        po_number="PO-2026-1004",
        vendor_id=v2.id,
        po_date=date(2026, 11, 5),
        total_before_gst=Decimal("150000.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
    )
    db.add_all([po1, po4])
    db.flush()

    po1_l1 = PoLine(po_id=po1.id, line_no=1, item_name="Corrugated Box 5-Ply 18x12x12 in", hsn_code="4819", qty_ordered=Decimal("1000"), unit_price=Decimal("42.50"), gst_rate=Decimal("18.00"))
    po1_l2 = PoLine(po_id=po1.id, line_no=2, item_name="Corrugated Box 3-Ply 12x10x8 in", hsn_code="4819", qty_ordered=Decimal("2000"), unit_price=Decimal("18.75"), gst_rate=Decimal("18.00"))
    po1_l3 = PoLine(po_id=po1.id, line_no=3, item_name="Bubble Wrap Roll 1m x 100m", hsn_code="3923", qty_ordered=Decimal("50"), unit_price=Decimal("1150.00"), gst_rate=Decimal("18.00"))
    po4_l1 = PoLine(po_id=po4.id, line_no=1, item_name="Steel Hex Nut M10 (Pack of 200)", hsn_code="7318", qty_ordered=Decimal("300"), unit_price=Decimal("260.00"), gst_rate=Decimal("18.00"))
    po4_l2 = PoLine(po_id=po4.id, line_no=2, item_name="Slotted Angle Storage Rack 4ft 4-Shelf", hsn_code="7326", qty_ordered=Decimal("20"), unit_price=Decimal("3600.00"), gst_rate=Decimal("18.00"))
    db.add_all([po1_l1, po1_l2, po1_l3, po4_l1, po4_l2])
    db.flush()

    dn1 = DeliveryNote(po_id=po1.id, dn_number="DN-SBP-5521", received_date=date(2026, 11, 8))
    dn4 = DeliveryNote(po_id=po4.id, dn_number="DN-KST-7744", received_date=date(2026, 11, 14))
    db.add_all([dn1, dn4])
    db.flush()

    db.add_all(
        [
            DnLine(dn_id=dn1.id, po_line_id=po1_l1.id, item_name=po1_l1.item_name, qty_received=Decimal("1000"), qty_accepted=Decimal("1000")),
            DnLine(dn_id=dn1.id, po_line_id=po1_l2.id, item_name=po1_l2.item_name, qty_received=Decimal("2000"), qty_accepted=Decimal("2000")),
            DnLine(dn_id=dn1.id, po_line_id=po1_l3.id, item_name=po1_l3.item_name, qty_received=Decimal("50"), qty_accepted=Decimal("50")),
            DnLine(dn_id=dn4.id, po_line_id=po4_l1.id, item_name=po4_l1.item_name, qty_received=Decimal("300"), qty_accepted=Decimal("300")),
            DnLine(dn_id=dn4.id, po_line_id=po4_l2.id, item_name=po4_l2.item_name, qty_received=Decimal("20"), qty_accepted=Decimal("20")),
        ]
    )
    db.flush()
    return {"v1": v1.id, "v2": v2.id, "po1": po1.id, "po4": po4.id, "po1_l1": po1_l1.id}


def _create_inv_record(
    db,
    *,
    uid: int,
    sha: str,
    inv_no: str,
    inv_date: date,
    po_ref: str,
    vendor_id: int | None,
    po_id: int | None,
    supplier_gstin: str,
    place_of_supply: str,
    tax_type: str,
    taxable: Decimal,
    cgst: Decimal,
    sgst: Decimal,
    igst: Decimal,
    grand_total: Decimal,
    line_specs: list[tuple[str, str, Decimal, Decimal, Decimal]],
) -> tuple[Invoice, tuple[InvoiceLineInput, ...]]:
    doc = UploadedDocument(
        file_sha256=sha,
        original_filename=f"{sha[:8]}.pdf",
        storage_path=f"data/uploads/2026/11/{sha}.pdf",
        mime_type="application/pdf",
        file_size_bytes=4096,
        page_count=1,
        uploaded_by=uid,
    )
    db.add(doc)
    db.flush()

    inv = Invoice(
        document_id=doc.id,
        uploaded_by=uid,
        vendor_id=vendor_id,
        po_id=po_id,
        invoice_number_raw=inv_no,
        normalized_invoice_number=None,
        invoice_date=inv_date,
        po_ref_raw=po_ref,
        supplier_gstin_raw=supplier_gstin,
        buyer_gstin_raw="36AADCD4821K1ZN",
        place_of_supply=place_of_supply,
        tax_type=tax_type,
        taxable_value=taxable,
        cgst_amount=cgst,
        sgst_amount=sgst,
        igst_amount=igst,
        grand_total=grand_total,
        status="Extracting",
    )
    db.add(inv)
    db.flush()

    att = ExtractionAttempt(
        invoice_id=inv.id,
        attempt_no=1,
        provider="mock",
        model_name="stage3-test",
        prompt_version="v1",
        status="Succeeded",
    )
    db.add(att)
    db.flush()
    inv.current_extraction_attempt_id = att.id

    line_inputs: list[InvoiceLineInput] = []
    for idx, (name, hsn, qty, price, rate) in enumerate(line_specs, 1):
        l_taxable = compute_line_amount(qty, price)
        l_tax = compute_gst_amount(l_taxable, rate)
        l_total = l_taxable + l_tax
        db_line = InvoiceLine(
            invoice_id=inv.id,
            extraction_attempt_id=att.id,
            version_no=1,
            line_no=idx,
            line_type="ITEM",
            item_name=name,
            hsn_code=hsn,
            qty=qty,
            unit_price=price,
            gst_rate=rate,
            taxable_amount=l_taxable,
            tax_amount=l_tax,
            line_total=l_total,
        )
        db.add(db_line)
        db.flush()
        line_inputs.append(
            InvoiceLineInput(
                line_no=idx,
                line_type="ITEM",
                item_name=name,
                hsn_code=hsn,
                qty=qty,
                unit_price=price,
                gst_rate=rate,
                taxable_amount=l_taxable,
                tax_amount=l_tax,
                line_total=l_total,
                db_line_id=db_line.id,
            )
        )
    return inv, tuple(line_inputs)


def test_db_load_match_persist_s01_s04_and_version_preservation(clean_db, seed_users) -> None:
    with clean_db() as db:
        ids = _seed_stage3_masters(db)
        uid = seed_users["uploader1"]

        # Load Admin-configurable tolerances directly from MySQL system_config
        tol_cfg = load_tolerance_config(db)
        assert tol_cfg.price_tolerance_pct == Decimal("0.01")
        assert tol_cfg.invoice_total_tolerance == Decimal("1.00")

        # Update floor config dynamically and confirm repository picks it up
        floor_row = db.get(SystemConfig, "price_tolerance_floor")
        assert floor_row is not None
        floor_row.config_value = "0.75"
        db.flush()
        assert load_tolerance_config(db).price_tolerance_floor == Decimal("0.75")
        floor_row.config_value = "0.50"
        db.flush()

        # S01 clean match from MySQL masters + persistence
        inv1, l1 = _create_inv_record(
            db, uid=uid, sha="a1" * 32, inv_no="SBP/26-27/0417", inv_date=date(2026, 11, 8),
            po_ref="PO-2026-1001", vendor_id=ids["v1"], po_id=ids["po1"],
            supplier_gstin="36ABBFS7731M1ZR", place_of_supply="Telangana (36)", tax_type="CGST+SGST",
            taxable=Decimal("137500.00"), cgst=Decimal("12375.00"), sgst=Decimal("12375.00"),
            igst=Decimal("0.00"), grand_total=Decimal("162250.00"),
            line_specs=[
                ("Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("1000"), Decimal("42.50"), Decimal("18.00")),
                ("Corrugated Box 3-Ply 12x10x8 in", "4819", Decimal("2000"), Decimal("18.75"), Decimal("18.00")),
                ("Bubble Wrap Roll 1m x 100m", "3923", Decimal("50"), Decimal("1150.00"), Decimal("18.00")),
            ],
        )
        v1 = load_vendor_snapshot(db, vendor_id=ids["v1"])
        po1, dns1 = load_po_and_grn_snapshots(db, "PO-2026-1001")
        hsn = load_hsn_rate_snapshots(db)
        ex1 = load_existing_invoice_snapshots(db, vendor_id=ids["v1"], po_id=ids["po1"], file_sha256="a1" * 32)
        res1 = evaluate_invoice_matching(
            invoice=InvoiceMatchInput(
                invoice_id=inv1.id, file_sha256="a1" * 32, invoice_number_raw="SBP/26-27/0417",
                invoice_date=date(2026, 11, 8), po_ref_raw="PO-2026-1001",
                supplier_gstin_raw="36ABBFS7731M1ZR", buyer_gstin_raw="36AADCD4821K1ZN",
                place_of_supply="Telangana (36)", tax_type="CGST+SGST",
                taxable_value=Decimal("137500.00"), cgst_amount=Decimal("12375.00"),
                sgst_amount=Decimal("12375.00"), grand_total=Decimal("162250.00"), lines=l1,
            ),
            vendor=v1, po=po1, delivery_notes=dns1, hsn_rates=hsn, existing_invoices=ex1, config=tol_cfg,
        )
        run1 = persist_matching_run(db, invoice=inv1, result=res1, trigger_type="Initial", triggered_by=uid)
        assert inv1.status == "Matched"
        assert run1.version_no == 1

        # Re-run persists version 2 without overwriting version 1
        run2 = persist_matching_run(db, invoice=inv1, result=res1, trigger_type="HumanCorrection", triggered_by=seed_users["reviewer1"])
        assert run2.version_no == 2
        assert db.query(MatchingRun).filter(MatchingRun.invoice_id == inv1.id).count() == 2

        # S04 GST mismatch persisted from live DB masters
        inv4, l4 = _create_inv_record(
            db, uid=uid, sha="b4" * 32, inv_no="KST/2026/1203", inv_date=date(2026, 11, 14),
            po_ref="PO-2026-1004", vendor_id=ids["v2"], po_id=ids["po4"],
            supplier_gstin="27AAKFK2290Q1ZN", place_of_supply="Telangana (36)", tax_type="CGST+SGST",
            taxable=Decimal("150000.00"), cgst=Decimal("17100.00"), sgst=Decimal("17100.00"),
            igst=Decimal("0.00"), grand_total=Decimal("184200.00"),
            line_specs=[
                ("Steel Hex Nut M10 (Pack of 200)", "7318", Decimal("300"), Decimal("260.00"), Decimal("18.00")),
                ("Slotted Angle Storage Rack 4ft 4-Shelf", "7326", Decimal("20"), Decimal("3600.00"), Decimal("28.00")),
            ],
        )
        v2 = load_vendor_snapshot(db, vendor_id=ids["v2"])
        po4, dns4 = load_po_and_grn_snapshots(db, "PO-2026-1004")
        res4 = evaluate_invoice_matching(
            invoice=InvoiceMatchInput(
                invoice_id=inv4.id, file_sha256="b4" * 32, invoice_number_raw="KST/2026/1203",
                invoice_date=date(2026, 11, 14), po_ref_raw="PO-2026-1004",
                supplier_gstin_raw="27AAKFK2290Q1ZN", buyer_gstin_raw="36AADCD4821K1ZN",
                place_of_supply="Telangana (36)", tax_type="CGST+SGST",
                taxable_value=Decimal("150000.00"), cgst_amount=Decimal("17100.00"),
                sgst_amount=Decimal("17100.00"), grand_total=Decimal("184200.00"), lines=l4,
            ),
            vendor=v2, po=po4, delivery_notes=dns4, hsn_rates=hsn, existing_invoices=(), config=tol_cfg,
        )
        persist_matching_run(db, invoice=inv4, result=res4)
        db.commit()

        assert inv4.status == "Flagged"
        s04_findings = db.query(MatchingFinding).filter(MatchingFinding.invoice_id == inv4.id).all()
        assert len([f for f in s04_findings if f.finding_code == "GST_MISMATCH"]) == 2
        assert all(not f.is_overridable for f in s04_findings)


def test_db_sha256_duplicate_audit_event_and_rejected_duplicate_registration(clean_db, seed_users) -> None:
    with clean_db() as db:
        ids = _seed_stage3_masters(db)
        uid = seed_users["uploader1"]

        inv1, l1 = _create_inv_record(
            db, uid=uid, sha="f1" * 32, inv_no="SBP/26-27/0417", inv_date=date(2026, 11, 8),
            po_ref="PO-2026-1001", vendor_id=ids["v1"], po_id=ids["po1"],
            supplier_gstin="36ABBFS7731M1ZR", place_of_supply="36", tax_type="CGST+SGST",
            taxable=Decimal("137500.00"), cgst=Decimal("12375.00"), sgst=Decimal("12375.00"),
            igst=Decimal("0.00"), grand_total=Decimal("162250.00"),
            line_specs=[("Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("1000"), Decimal("42.50"), Decimal("18.00"))],
        )
        inv1.normalized_invoice_number = "SBP/26-27/0417"
        inv1.status = "Rejected"  # Rejected MUST still block duplicate re-submission AND exclude from cumulative qty
        db.flush()

        # SHA-256 re-upload lookup + audit event append
        existing_doc = find_existing_document_by_sha256(db, "f1" * 32)
        assert existing_doc is not None and existing_doc.invoices[0].id == inv1.id
        record_sha256_duplicate_upload_event(
            db,
            existing_invoice=inv1,
            actor_id=uid,
            actor_role_snapshot="Uploader",
            file_sha256="f1" * 32,
            original_filename="reupload.pdf",
        )
        db.commit()

        assert db.query(AuditEvent).filter(AuditEvent.action == "DUPLICATE_SHA256_UPLOAD_ATTEMPT").count() == 1
        assert verify_audit_chain(db).valid is True

        # New PDF bytes with same (vendor, normalized invoice number) vs Rejected invoice -> Duplicate
        inv_dup, l_dup = _create_inv_record(
            db, uid=uid, sha="f2" * 32, inv_no=" sbp / 26-27 / 0417 ", inv_date=date(2026, 11, 15),
            po_ref="PO-2026-1001", vendor_id=ids["v1"], po_id=ids["po1"],
            supplier_gstin="36ABBFS7731M1ZR", place_of_supply="36", tax_type="CGST+SGST",
            taxable=Decimal("42500.00"), cgst=Decimal("3825.00"), sgst=Decimal("3825.00"),
            igst=Decimal("0.00"), grand_total=Decimal("50150.00"),
            line_specs=[("Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("1000"), Decimal("42.50"), Decimal("18.00"))],
        )
        v1 = load_vendor_snapshot(db, vendor_id=ids["v1"])
        po1, dns1 = load_po_and_grn_snapshots(db, "PO-2026-1001")
        hsn = load_hsn_rate_snapshots(db)
        ex = load_existing_invoice_snapshots(db, vendor_id=ids["v1"], po_id=ids["po1"], file_sha256="f2" * 32)
        res_dup = evaluate_invoice_matching(
            invoice=InvoiceMatchInput(
                invoice_id=inv_dup.id, file_sha256="f2" * 32, invoice_number_raw=" sbp / 26-27 / 0417 ",
                invoice_date=date(2026, 11, 15), po_ref_raw="PO-2026-1001",
                supplier_gstin_raw="36ABBFS7731M1ZR", buyer_gstin_raw="36AADCD4821K1ZN",
                place_of_supply="36", tax_type="CGST+SGST",
                taxable_value=Decimal("42500.00"), cgst_amount=Decimal("3825.00"),
                sgst_amount=Decimal("3825.00"), grand_total=Decimal("50150.00"), lines=l_dup,
            ),
            vendor=v1, po=po1, delivery_notes=dns1, hsn_rates=hsn, existing_invoices=ex, config=load_tolerance_config(db),
        )
        persist_matching_run(db, invoice=inv_dup, result=res_dup)
        db.commit()

        assert inv_dup.status == "Duplicate"
        assert inv_dup.canonical_registry_key is None
        assert not any(f.finding_code == "CUMULATIVE_QTY_EXCEEDED" for f in res_dup.findings)


def test_db_cumulative_approved_billing_over_limit_across_multiple_invoices(clean_db, seed_users) -> None:
    with clean_db() as db:
        ids = _seed_stage3_masters(db)
        uid = seed_users["uploader1"]

        # Invoice A: Approved, billed 700 of 1000 accepted units on PO line 1
        inv_a, l_a = _create_inv_record(
            db, uid=uid, sha="c1" * 32, inv_no="SBP/26-27/0501", inv_date=date(2026, 11, 9),
            po_ref="PO-2026-1001", vendor_id=ids["v1"], po_id=ids["po1"],
            supplier_gstin="36ABBFS7731M1ZR", place_of_supply="36", tax_type="CGST+SGST",
            taxable=Decimal("29750.00"), cgst=Decimal("2677.50"), sgst=Decimal("2677.50"),
            igst=Decimal("0.00"), grand_total=Decimal("35105.00"),
            line_specs=[("Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("700"), Decimal("42.50"), Decimal("18.00"))],
        )
        inv_a.normalized_invoice_number = "SBP/26-27/0501"
        inv_a.lines[0].matched_po_line_id = ids["po1_l1"]
        inv_a.status = "Approved"
        db.commit()

        # Invoice B: Bills 350 -> 700 + 350 = 1050 > 1000 accepted -> CUMULATIVE_QTY_EXCEEDED Flagged
        inv_b, l_b = _create_inv_record(
            db, uid=uid, sha="c2" * 32, inv_no="SBP/26-27/0502", inv_date=date(2026, 11, 18),
            po_ref="PO-2026-1001", vendor_id=ids["v1"], po_id=ids["po1"],
            supplier_gstin="36ABBFS7731M1ZR", place_of_supply="36", tax_type="CGST+SGST",
            taxable=Decimal("14875.00"), cgst=Decimal("1338.75"), sgst=Decimal("1338.75"),
            igst=Decimal("0.00"), grand_total=Decimal("17552.50"),
            line_specs=[("Corrugated Box 5-Ply 18x12x12 in", "4819", Decimal("350"), Decimal("42.50"), Decimal("18.00"))],
        )
        v1 = load_vendor_snapshot(db, vendor_id=ids["v1"])
        po1, dns1 = load_po_and_grn_snapshots(db, "PO-2026-1001")
        hsn = load_hsn_rate_snapshots(db)
        ex_b = load_existing_invoice_snapshots(db, vendor_id=ids["v1"], po_id=ids["po1"], file_sha256="c2" * 32)
        res_b = evaluate_invoice_matching(
            invoice=InvoiceMatchInput(
                invoice_id=inv_b.id, file_sha256="c2" * 32, invoice_number_raw="SBP/26-27/0502",
                invoice_date=date(2026, 11, 18), po_ref_raw="PO-2026-1001",
                supplier_gstin_raw="36ABBFS7731M1ZR", buyer_gstin_raw="36AADCD4821K1ZN",
                place_of_supply="36", tax_type="CGST+SGST",
                taxable_value=Decimal("14875.00"), cgst_amount=Decimal("1338.75"),
                sgst_amount=Decimal("1338.75"), grand_total=Decimal("17552.50"), lines=l_b,
            ),
            vendor=v1, po=po1, delivery_notes=dns1, hsn_rates=hsn, existing_invoices=ex_b, config=load_tolerance_config(db),
        )
        persist_matching_run(db, invoice=inv_b, result=res_b)
        db.commit()

        assert inv_b.status == "Flagged"
        qty_findings = db.query(MatchingFinding).filter(
            MatchingFinding.invoice_id == inv_b.id,
            MatchingFinding.finding_code == "CUMULATIVE_QTY_EXCEEDED",
        ).all()
        assert len(qty_findings) == 1
        assert qty_findings[0].is_overridable is False
