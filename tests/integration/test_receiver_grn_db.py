"""Integration tests for Goods Receiver PO visibility, partial/damaged GRN submission, and RBAC."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import hash_password
from app.db.models.audit import AuditEvent
from app.db.models.auth import Role, User, UserRole
from app.db.models.masters import PoLine, PurchaseOrder, Vendor

pytestmark = pytest.mark.integration


def _seed_receiver_and_po(clean_db) -> dict[str, int]:
    with clean_db() as db:
        receiver_role = db.execute(select(Role).where(Role.name == "Receiver")).scalar_one()
        pw = hash_password("TestPass#2026")
        rec1 = User(full_name="Receiver One", username="receiver1", email="rec1@deccan.local", password_hash=pw)
        rec2 = User(full_name="Receiver Two", username="receiver2", email="rec2@deccan.local", password_hash=pw)
        vendor = Vendor(
            name="Konkan Steel Supplies",
            gstin="27AABCK1234L1Z9",
            state_name="Maharashtra",
            state_code="27",
        )
        db.add_all([rec1, rec2, vendor])
        db.flush()
        db.add_all([
            UserRole(user_id=rec1.id, role_id=receiver_role.id),
            UserRole(user_id=rec2.id, role_id=receiver_role.id),
        ])

        po_open = PurchaseOrder(
            po_number="PO-2026-REC-01",
            vendor_id=vendor.id,
            po_date=date(2026, 12, 10),
            total_before_gst=Decimal("10000.00"),
            bill_to_state_code="36",
            ship_to_state_code="36",
            status="open",
            assigned_receiver_id=rec1.id,
        )
        po_unassigned = PurchaseOrder(
            po_number="PO-2026-REC-02",
            vendor_id=vendor.id,
            po_date=date(2026, 12, 11),
            total_before_gst=Decimal("5000.00"),
            bill_to_state_code="36",
            ship_to_state_code="36",
            status="open",
            assigned_receiver_id=None,
        )
        db.add_all([po_open, po_unassigned])
        db.flush()

        line1 = PoLine(
            po_id=po_open.id,
            line_no=1,
            item_code="STL-100",
            item_name="Steel Storage Rack",
            hsn_code="7326",
            qty_ordered=Decimal("100.0000"),
            unit_price=Decimal("100.0000"),
            gst_rate=Decimal("18.00"),
        )
        line2 = PoLine(
            po_id=po_unassigned.id,
            line_no=1,
            item_code="BOX-20",
            item_name="Packaging Box",
            hsn_code="4819",
            qty_ordered=Decimal("50.0000"),
            unit_price=Decimal("100.0000"),
            gst_rate=Decimal("18.00"),
        )
        db.add_all([line1, line2])
        db.commit()
        return {
            "receiver1": rec1.id,
            "receiver2": rec2.id,
            "po_assigned": po_open.id,
            "po_line_assigned": line1.id,
            "po_unassigned": po_unassigned.id,
        }


def test_receiver_grn_partial_damaged_overreceipt_and_audit(fastapi_app, seed_users, clean_db) -> None:
    ids = _seed_receiver_and_po(clean_db)

    # Non-Receiver (Reviewer / Uploader / Admin) blocked from /api/v1/receiver/*
    rev_client = TestClient(fastapi_app)
    rev_client.post("/api/v1/auth/login", json={"username": "reviewer1", "password": "TestPass#2026"})
    assert rev_client.get("/api/v1/receiver/purchase-orders").status_code == 403

    # Receiver1 logs in via receiver portal
    rec1 = TestClient(fastapi_app)
    login = rec1.post(
        "/api/v1/auth/login",
        json={"username": "receiver1", "password": "TestPass#2026", "portal": "receiver"},
    )
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]

    # Receiver1 sees both assigned and unassigned POs
    po_list = rec1.get("/api/v1/receiver/purchase-orders")
    assert po_list.status_code == 200
    assert po_list.json()["total"] == 2

    # Accepted > Received rejected cleanly
    bad_acc = rec1.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": csrf},
        json={
            "po_id": ids["po_assigned"],
            "received_date": "2026-12-16",
            "lines": [
                {
                    "po_line_id": ids["po_line_assigned"],
                    "qty_received": "20",
                    "qty_accepted": "25",
                    "qty_rejected": "0",
                }
            ],
        },
    )
    assert bad_acc.status_code == 422

    # Over-receipt beyond ordered qty rejected cleanly
    bad_over = rec1.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": csrf},
        json={
            "po_id": ids["po_assigned"],
            "received_date": "2026-12-16",
            "lines": [
                {
                    "po_line_id": ids["po_line_assigned"],
                    "qty_received": "105",
                    "qty_accepted": "105",
                    "qty_rejected": "0",
                }
            ],
        },
    )
    assert bad_over.status_code == 422
    assert bad_over.json()["error_code"] == "GRN_QTY_EXCEEDS_REMAINING_PO"

    # Partial + damaged/rejected delivery succeeds (60 received: 50 accepted, 10 damaged)
    grn1 = rec1.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": csrf},
        json={
            "po_id": ids["po_assigned"],
            "received_date": "2026-12-16",
            "remarks": "10 cartons crushed on pallet 2",
            "lines": [
                {
                    "po_line_id": ids["po_line_assigned"],
                    "qty_received": "60",
                    "qty_accepted": "50",
                    "qty_rejected": "10",
                    "remarks": "Damaged corners",
                }
            ],
        },
    )
    assert grn1.status_code == 201
    g1_body = grn1.json()
    assert g1_body["po_number"] == "PO-2026-REC-01"
    assert g1_body["receiver_username"] == "receiver1"
    assert Decimal(g1_body["lines"][0]["qty_accepted"]) == Decimal("50.0000")
    assert Decimal(g1_body["lines"][0]["qty_rejected"]) == Decimal("10.0000")

    # Remaining qty updates to 50.0000; attempting 55 fails, 50 succeeds
    detail = rec1.get(f"/api/v1/receiver/purchase-orders/{ids['po_assigned']}")
    assert detail.status_code == 200
    assert Decimal(detail.json()["lines"][0]["remaining_qty"]) == Decimal("50.0000")

    too_much_second = rec1.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": csrf},
        json={
            "po_id": ids["po_assigned"],
            "received_date": "2026-12-17",
            "lines": [
                {
                    "po_line_id": ids["po_line_assigned"],
                    "qty_received": "55",
                    "qty_accepted": "55",
                    "qty_rejected": "0",
                }
            ],
        },
    )
    assert too_much_second.status_code == 422

    grn2 = rec1.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": csrf},
        json={
            "po_id": ids["po_assigned"],
            "received_date": "2026-12-17",
            "lines": [
                {
                    "po_line_id": ids["po_line_assigned"],
                    "qty_received": "50",
                    "qty_accepted": "50",
                    "qty_rejected": "0",
                }
            ],
        },
    )
    assert grn2.status_code == 201

    # Audit events recorded for both GRNs
    with clean_db() as db:
        grn_events = db.execute(
            select(AuditEvent).where(AuditEvent.action == "GRN_SUBMITTED")
        ).scalars().all()
        assert len(grn_events) == 2

    # Receiver2 cannot see or inspect PO assigned specifically to Receiver1
    rec2 = TestClient(fastapi_app)
    rec2.post("/api/v1/auth/login", json={"username": "receiver2", "password": "TestPass#2026", "portal": "receiver"})
    rec2_list = rec2.get("/api/v1/receiver/purchase-orders")
    assert rec2_list.status_code == 200
    assert [p["id"] for p in rec2_list.json()["items"]] == [ids["po_unassigned"]]
    assert rec2.get(f"/api/v1/receiver/purchase-orders/{ids['po_assigned']}").status_code == 403

    # Receiver1 cannot access invoice upload, invoice queue, or financial approval routes
    assert rec1.get("/api/v1/invoices").status_code == 403
    assert rec1.post("/api/v1/invoices/upload", headers={"X-CSRF-Token": csrf}).status_code == 403
    assert rec1.post("/api/v1/invoices/1/approve", headers={"X-CSRF-Token": csrf}, json={}).status_code == 403


def test_admin_po_creation_assignment_grn_and_reviewer_matching(
    test_settings: Settings,
    seed_users: dict[str, int],
    clean_db,
    tmp_path: Path,
) -> None:
    import zipfile
    from pathlib import Path
    from app.db.models.masters import HsnRate
    from app.extraction.llm_adapter import MockFixtureExtractor
    from app.main import create_app
    from tests.extraction.test_evidence_grounding import _build_valid_s01_payload

    cfg = test_settings.model_copy(update={"UPLOAD_STORAGE_DIR": tmp_path / "uploads"})
    app = create_app(settings=cfg, session_factory=clean_db)
    app.state.extractor_override = MockFixtureExtractor(default_payload=_build_valid_s01_payload())

    # Provision two Receiver users and HSN defaults for S01 three-way matching
    with clean_db() as db:
        rec_role = db.execute(select(Role).where(Role.name == "Receiver")).scalar_one()
        pw = hash_password("TestPass#2026")
        r_alpha = User(full_name="Receiver Alpha", username="rec_alpha", email="ralpha@deccan.local", password_hash=pw)
        r_beta = User(full_name="Receiver Beta", username="rec_beta", email="rbeta@deccan.local", password_hash=pw)
        db.add_all([r_alpha, r_beta])
        db.flush()
        db.add_all([
            UserRole(user_id=r_alpha.id, role_id=rec_role.id),
            UserRole(user_id=r_beta.id, role_id=rec_role.id),
        ])
        db.add_all([
            HsnRate(hsn_code="4819", description="Corrugated Cartons", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="3923", description="Packaging Films", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
        ])
        db.commit()
        r_alpha_id = r_alpha.id

    admin = TestClient(app)
    a_login = admin.post("/api/v1/auth/login", json={"username": "admin1", "password": "TestPass#2026", "portal": "admin"})
    assert a_login.status_code == 200
    a_csrf = a_login.json()["csrf_token"]

    uploader = TestClient(app)
    u_login = uploader.post("/api/v1/auth/login", json={"username": "uploader1", "password": "TestPass#2026", "portal": "uploader"})
    assert u_login.status_code == 200
    u_csrf = u_login.json()["csrf_token"]

    rec_alpha = TestClient(app)
    ra_login = rec_alpha.post("/api/v1/auth/login", json={"username": "rec_alpha", "password": "TestPass#2026", "portal": "receiver"})
    assert ra_login.status_code == 200
    ra_csrf = ra_login.json()["csrf_token"]

    rec_beta = TestClient(app)
    rb_login = rec_beta.post("/api/v1/auth/login", json={"username": "rec_beta", "password": "TestPass#2026", "portal": "receiver"})
    assert rb_login.status_code == 200

    reviewer = TestClient(app)
    rev_login = reviewer.post("/api/v1/auth/login", json={"username": "reviewer1", "password": "TestPass#2026"})
    assert rev_login.status_code == 200
    rev_csrf = rev_login.json()["csrf_token"]

    # Unauthorized roles cannot create vendors, create POs, assign POs, or submit GRNs
    assert uploader.post("/api/v1/admin/vendors", headers={"X-CSRF-Token": u_csrf}, json={}).status_code == 403
    assert rec_alpha.post("/api/v1/admin/purchase-orders", headers={"X-CSRF-Token": ra_csrf}, json={}).status_code == 403
    assert rec_alpha.patch("/api/v1/admin/purchase-orders/1/assign-receiver", headers={"X-CSRF-Token": ra_csrf}, json={"assigned_receiver_id": r_alpha_id}).status_code == 403
    assert uploader.post("/api/v1/receiver/grns", headers={"X-CSRF-Token": u_csrf}, json={}).status_code == 403

    # 1. Admin creates supplier
    v_resp = admin.post(
        "/api/v1/admin/vendors",
        headers={"X-CSRF-Token": a_csrf},
        json={
            "name": "Sri Balaji Packaging Industries",
            "gstin": "36ABBFS7731M1ZR",
            "state_name": "Telangana",
            "state_code": "36",
        },
    )
    assert v_resp.status_code == 201, v_resp.text
    vendor_id = v_resp.json()["id"]

    # 2. Admin creates Purchase Order PO-2026-1001 initially unassigned, then assigns to rec_alpha
    po_payload = {
        "po_number": "PO-2026-1001",
        "vendor_id": vendor_id,
        "po_date": "2026-11-01",
        "expected_delivery_date": "2026-11-06",
        "bill_to_state_code": "36",
        "ship_to_state_code": "36",
        "lines": [
            {"item_name": "Corrugated Box 5-Ply 18x12x12 in", "hsn_code": "4819", "qty_ordered": "1000", "unit_price": "42.50", "gst_rate": "18.00"},
            {"item_name": "Corrugated Box 3-Ply 12x10x8 in", "hsn_code": "4819", "qty_ordered": "2000", "unit_price": "18.75", "gst_rate": "18.00"},
            {"item_name": "Bubble Wrap Roll 1m x 100m", "hsn_code": "3923", "qty_ordered": "50", "unit_price": "1150.00", "gst_rate": "18.00"},
        ],
    }
    po_resp = admin.post("/api/v1/admin/purchase-orders", headers={"X-CSRF-Token": a_csrf}, json=po_payload)
    assert po_resp.status_code == 201, po_resp.text
    po_data = po_resp.json()
    po_id = po_data["po"]["id"]
    assert po_data["po"]["total_before_gst"] == "137500.00"
    assert po_data["po"]["total_po_value"] == "162250.00"
    assert po_data["po"]["expected_delivery_date"] == "2026-11-06"

    # Duplicate PO number rejected
    assert admin.post("/api/v1/admin/purchase-orders", headers={"X-CSRF-Token": a_csrf}, json=po_payload).status_code == 409

    # Assign non-Receiver rejected
    assert admin.patch(
        f"/api/v1/admin/purchase-orders/{po_id}/assign-receiver",
        headers={"X-CSRF-Token": a_csrf},
        json={"assigned_receiver_id": seed_users["uploader1"]},
    ).status_code == 422

    # Assign to active rec_alpha
    assign_resp = admin.patch(
        f"/api/v1/admin/purchase-orders/{po_id}/assign-receiver",
        headers={"X-CSRF-Token": a_csrf},
        json={"assigned_receiver_id": r_alpha_id},
    )
    assert assign_resp.status_code == 200
    assert assign_resp.json()["po"]["assigned_receiver_username"] == "rec_alpha"

    # 3. Uploader uploads S01 PDF BEFORE GRN exists -> Missing GRN blocker Flagged
    zip_path = Path(__file__).resolve().parents[2] / "invoice_agent_test_data.zip"
    with zipfile.ZipFile(zip_path) as zf:
        s01_pdf = zf.read("pdfs/S01_invoice_SBP-26-27-0417.pdf")
    inv_resp = uploader.post(
        "/api/v1/invoices/upload",
        headers={"X-CSRF-Token": u_csrf},
        files={"file": ("S01.pdf", s01_pdf, "application/pdf")},
    )
    assert inv_resp.status_code == 201, inv_resp.text
    inv_id = inv_resp.json()["invoice_id"]
    inv_detail_before = reviewer.get(f"/api/v1/invoices/{inv_id}").json()
    assert inv_detail_before["status"] == "Flagged"
    assert any(f["finding_code"] == "MISSING_GRN" for f in inv_detail_before["current_matching_run"]["findings"])
    assert inv_detail_before["linked_po_summary"]["po_number"] == "PO-2026-1001"
    assert inv_detail_before["linked_grns"] == []

    # 4. rec_alpha sees PO; rec_beta cannot see or inspect it
    assert [p["id"] for p in rec_alpha.get("/api/v1/receiver/purchase-orders").json()["items"]] == [po_id]
    assert rec_beta.get("/api/v1/receiver/purchase-orders").json()["items"] == []
    assert rec_beta.get(f"/api/v1/receiver/purchase-orders/{po_id}").status_code == 403

    # 5. Accepted + Rejected != Received must be rejected
    line_ids = [ln["id"] for ln in po_data["lines"]]
    bad_split = rec_alpha.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": ra_csrf},
        json={
            "po_id": po_id,
            "received_date": "2026-11-05",
            "lines": [{"po_line_id": line_ids[0], "qty_received": "10", "qty_accepted": "6", "qty_rejected": "2"}],
        },
    )
    assert bad_split.status_code == 422

    # 6. Partial delivery with rejected/damaged units on line 1 (600 received: 500 accepted, 100 rejected)
    grn_part = rec_alpha.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": ra_csrf},
        json={
            "po_id": po_id,
            "received_date": "2026-11-05",
            "remarks": "Partial lot 1 with 100 damaged",
            "lines": [
                {"po_line_id": line_ids[0], "qty_received": "600", "qty_accepted": "500", "qty_rejected": "100", "remarks": "Wet cartons"},
            ],
        },
    )
    assert grn_part.status_code == 201, grn_part.text
    assert grn_part.json()["status"] == "Partial Reject"
    assert admin.get(f"/api/v1/admin/purchase-orders/{po_id}").json()["po"]["delivery_status"] == "partially_received"

    # Re-run Reviewer matching now: rejected 100 must NOT count as accepted (500 accepted < 1000 billed -> CUMULATIVE_QTY_EXCEEDED)
    re_part = reviewer.post(
        f"/api/v1/invoices/{inv_id}/reprocess",
        headers={"X-CSRF-Token": rev_csrf},
        json={"mode": "matching"},
    )
    assert re_part.status_code == 200
    part_detail = reviewer.get(f"/api/v1/invoices/{inv_id}").json()
    part_codes = {f["finding_code"] for f in part_detail["current_matching_run"]["findings"]}
    assert "MISSING_GRN" not in part_codes
    assert "CUMULATIVE_QTY_EXCEEDED" in part_codes

    # 7. Second GRN delivers remaining accepted quantities -> completes PO
    grn_rest = rec_alpha.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": ra_csrf},
        json={
            "po_id": po_id,
            "received_date": "2026-11-06",
            "lines": [
                {"po_line_id": line_ids[0], "qty_received": "500", "qty_accepted": "500", "qty_rejected": "0"},
                {"po_line_id": line_ids[1], "qty_received": "2000", "qty_accepted": "2000", "qty_rejected": "0"},
                {"po_line_id": line_ids[2], "qty_received": "50", "qty_accepted": "50", "qty_rejected": "0"},
            ],
        },
    )
    assert grn_rest.status_code == 201, grn_rest.text
    assert admin.get(f"/api/v1/admin/purchase-orders/{po_id}").json()["po"]["delivery_status"] == "completed"

    # Additional GRN submission after completion is blocked
    after_full = rec_alpha.post(
        "/api/v1/receiver/grns",
        headers={"X-CSRF-Token": ra_csrf},
        json={
            "po_id": po_id,
            "received_date": "2026-11-07",
            "lines": [{"po_line_id": line_ids[0], "qty_received": "1", "qty_accepted": "1", "qty_rejected": "0"}],
        },
    )
    assert after_full.status_code == 409
    assert after_full.json()["error_code"] == "PO_ALREADY_FULLY_RECEIVED"

    # Reviewer re-runs matching -> Matched with linked GRNs visible
    re_full = reviewer.post(
        f"/api/v1/invoices/{inv_id}/reprocess",
        headers={"X-CSRF-Token": rev_csrf},
        json={"mode": "matching"},
    )
    assert re_full.status_code == 200
    full_detail = reviewer.get(f"/api/v1/invoices/{inv_id}").json()
    assert full_detail["status"] == "Matched"
    assert len(full_detail["linked_grns"]) == 2
    assert full_detail["linked_po_summary"]["delivery_status"] == "completed"
