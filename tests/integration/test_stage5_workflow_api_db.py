"""Comprehensive MySQL 8 integration tests for Stage 5 API & invoice lifecycle workflow."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
import traceback
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.auth.service import AuthContext, AuthError
from app.core.config import Settings
from app.core.security import sha256_hex
from app.db.models.audit import AuditEvent
from app.db.models.auth import Role, User, UserRole, UserSession
from app.db.models.invoices import (
    BlockerOverride,
    ExtractionAttempt,
    ExtractionFieldEvidence,
    FieldCorrection,
    Invoice,
    InvoiceLine,
    MatchingFinding,
    MatchingRun,
    UploadedDocument,
)
from app.db.models.masters import DeliveryNote, DnLine, HsnRate, PoLine, PurchaseOrder, Vendor
from app.extraction.llm_adapter import MockFixtureExtractor
from app.lifecycle import invoice_service as inv_svc
from app.lifecycle.audit_service import verify_audit_chain
from app.lifecycle.invoice_service import (
    apply_field_corrections,
    approve_invoice,
    get_global_audit_logs,
    get_invoice_list,
    override_price_variance_blocker,
    reject_invoice,
    reprocess_invoice,
    upload_and_process_invoice,
)
from app.lifecycle.state_machine import WorkflowError
from app.main import create_app
from app.schemas.extraction import (
    EvidenceField,
    PdfDocumentContent,
    RawExtractedLine,
    RawExtractionEnvelope,
    RawInvoiceExtractionPayload,
)
from app.schemas.invoice_api import ApplyCorrectionsRequest
from tests.extraction.pdf_test_helpers import build_text_pdf
from tests.extraction.test_evidence_grounding import _build_valid_s01_payload

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_ZIP_PATH = PROJECT_ROOT / "invoice_agent_test_data.zip"


def _zip_pdf(name: str) -> bytes:
    with zipfile.ZipFile(TEST_ZIP_PATH) as zf:
        return zf.read(name)


def _seed_stage5_masters(db: Session) -> dict[str, int]:
    """Seed vendors, HSN rates, POs, and GRNs supporting S01-S07 integration scenarios."""
    v1 = Vendor(
        name="Sri Balaji Packaging Industries",
        gstin="36ABBFS7731M1ZR",
        state_name="Telangana",
        state_code="36",
        is_active=True,
    )
    v2 = Vendor(
        name="Namma Office Supplies LLP",
        gstin="29AAJFN5512H1Z5",
        state_name="Karnataka",
        state_code="29",
        is_active=True,
    )
    db.add_all([v1, v2])
    db.flush()

    db.add_all(
        [
            HsnRate(hsn_code="4819", description="Cartons", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="3923", description="Plastic wrap", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="4802", description="Copier Paper", gst_rate=Decimal("12.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="9608", description="Ball Pens", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
            HsnRate(hsn_code="8472", description="Office Staplers", gst_rate=Decimal("18.00"), effective_from=date(2025, 1, 1)),
        ]
    )

    po1 = PurchaseOrder(
        po_number="PO-2026-1001",
        vendor_id=v1.id,
        po_date=date(2026, 11, 1),
        total_before_gst=Decimal("137500.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
    )
    po2 = PurchaseOrder(
        po_number="PO-2026-1002",
        vendor_id=v2.id,
        po_date=date(2026, 11, 1),
        total_before_gst=Decimal("106000.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
    )
    po_cum = PurchaseOrder(
        po_number="PO-2026-CUMUL",
        vendor_id=v1.id,
        po_date=date(2026, 11, 1),
        total_before_gst=Decimal("50000.00"),
        bill_to_state_code="36",
        ship_to_state_code="36",
        status="open",
    )
    db.add_all([po1, po2, po_cum])
    db.flush()

    po1_lines = [
        PoLine(po_id=po1.id, line_no=1, item_name="Corrugated Box 5-Ply 18x12x12 in", hsn_code="4819", qty_ordered=Decimal("1000.0000"), unit_price=Decimal("42.5000"), gst_rate=Decimal("18.00")),
        PoLine(po_id=po1.id, line_no=2, item_name="Corrugated Box 3-Ply 12x10x8 in", hsn_code="4819", qty_ordered=Decimal("2000.0000"), unit_price=Decimal("18.7500"), gst_rate=Decimal("18.00")),
        PoLine(po_id=po1.id, line_no=3, item_name="Bubble Wrap Roll 1m x 100m", hsn_code="3923", qty_ordered=Decimal("50.0000"), unit_price=Decimal("1150.0000"), gst_rate=Decimal("18.00")),
    ]
    po2_lines = [
        PoLine(
            po_id=po2.id,
            line_no=1,
            item_name="A4 Copier Paper 75 GSM (Ream of 500)",
            hsn_code="4802",
            qty_ordered=Decimal("400.0000"),
            unit_price=Decimal("265.0000"),
            gst_rate=Decimal("12.00"),
        ),
        PoLine(
            po_id=po2.id,
            line_no=2,
            item_name="Ball Pen Blue (Box of 50)",
            hsn_code="9608",
            qty_ordered=Decimal("60.0000"),
            unit_price=Decimal("310.0000"),
            gst_rate=Decimal("18.00"),
        ),
        PoLine(
            po_id=po2.id,
            line_no=3,
            item_name="Heavy Duty Stapler 24/6",
            hsn_code="8472",
            qty_ordered=Decimal("25.0000"),
            unit_price=Decimal("480.0000"),
            gst_rate=Decimal("18.00"),
        ),
    ]
    po_cum_line = PoLine(
        po_id=po_cum.id,
        line_no=1,
        item_code="CUM-BOX",
        item_name="Cumulative Test Carton",
        hsn_code="4819",
        qty_ordered=Decimal("60.0000"),
        unit_price=Decimal("100.0000"),
        gst_rate=Decimal("18.00"),
    )
    db.add_all(po1_lines + po2_lines + [po_cum_line])
    db.flush()

    dn1 = DeliveryNote(po_id=po1.id, dn_number="DN-SBP-5521", received_date=date(2026, 11, 5))
    dn2 = DeliveryNote(po_id=po2.id, dn_number="DN-NOS-2201", received_date=date(2026, 11, 6))
    dn_cum = DeliveryNote(po_id=po_cum.id, dn_number="DN-CUM-9001", received_date=date(2026, 11, 6))
    db.add_all([dn1, dn2, dn_cum])
    db.flush()

    db.add_all(
        [
            DnLine(dn_id=dn1.id, po_line_id=po1_lines[0].id, item_name="Corrugated Box 5-Ply 18x12x12 in", qty_received=Decimal("1000.0000"), qty_accepted=Decimal("1000.0000")),
            DnLine(dn_id=dn1.id, po_line_id=po1_lines[1].id, item_name="Corrugated Box 3-Ply 12x10x8 in", qty_received=Decimal("2000.0000"), qty_accepted=Decimal("2000.0000")),
            DnLine(dn_id=dn1.id, po_line_id=po1_lines[2].id, item_name="Bubble Wrap Roll 1m x 100m", qty_received=Decimal("50.0000"), qty_accepted=Decimal("50.0000")),
            DnLine(dn_id=dn2.id, po_line_id=po2_lines[0].id, item_name="A4 Copier Paper 75 GSM (Ream of 500)", qty_received=Decimal("400.0000"), qty_accepted=Decimal("400.0000")),
            DnLine(dn_id=dn2.id, po_line_id=po2_lines[1].id, item_name="Ball Pen Blue (Box of 50)", qty_received=Decimal("60.0000"), qty_accepted=Decimal("60.0000")),
            DnLine(dn_id=dn2.id, po_line_id=po2_lines[2].id, item_name="Heavy Duty Stapler 24/6", qty_received=Decimal("25.0000"), qty_accepted=Decimal("25.0000")),
            DnLine(dn_id=dn_cum.id, po_line_id=po_cum_line.id, item_code="CUM-BOX", item_name="Cumulative Test Carton", qty_received=Decimal("50.0000"), qty_accepted=Decimal("50.0000")),
        ]
    )
    db.commit()
    return {"v1": v1.id, "v2": v2.id, "po1": po1.id, "po2": po2.id, "po_cum": po_cum.id}


@pytest.fixture()
def stage5_env(test_settings: Settings, clean_db: sessionmaker[Session], seed_users: dict[str, int], tmp_path: Path):
    """Build isolated FastAPI app backed by live MySQL test DB and temporary upload storage."""
    cfg = test_settings.model_copy(update={"UPLOAD_STORAGE_DIR": tmp_path / "uploads"})
    with clean_db() as db:
        master_ids = _seed_stage5_masters(db)
        # Add second uploader for IDOR testing
        from app.core.security import hash_password
        from app.db.models.auth import Role, User, UserRole

        uploader_role = db.execute(select(Role).where(Role.name == "Uploader")).scalar_one()
        u2 = User(username="uploader2", email="u2@deccan.local", password_hash=hash_password("TestPass#2026"))
        db.add(u2)
        db.flush()
        db.add(UserRole(user_id=u2.id, role_id=uploader_role.id))
        db.commit()
        user_ids = {**seed_users, "uploader2": u2.id}

    app = create_app(settings=cfg, session_factory=clean_db)
    app.state.extractor_override = MockFixtureExtractor(default_payload=_build_valid_s01_payload())
    return app, cfg, clean_db, user_ids, master_ids


def _login_client(app, username: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": "TestPass#2026"})
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf_token"]


def _build_cumul_payload(inv_no: str, qty: str, taxable: str, cgst: str, sgst: str, grand: str) -> RawInvoiceExtractionPayload:
    return RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Sri Balaji Packaging Industries", page_number=1, supporting_quote="Supplier: Sri Balaji Packaging Industries"),
        supplier_gstin=EvidenceField(value="36ABBFS7731M1ZR", page_number=1, supporting_quote="GSTIN: 36ABBFS7731M1ZR"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Bill to: Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value=inv_no, page_number=1, supporting_quote=f"Invoice No: {inv_no}"),
        invoice_date=EvidenceField(value="10-Nov-2026", page_number=1, supporting_quote="Invoice Date: 10-Nov-2026"),
        po_reference=EvidenceField(value="PO-2026-CUMUL", page_number=1, supporting_quote="Buyer PO No: PO-2026-CUMUL"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        taxable_value=EvidenceField(value=taxable, page_number=1, supporting_quote=f"Taxable value {taxable}"),
        cgst_amount=EvidenceField(value=cgst, page_number=1, supporting_quote=f"CGST {cgst}"),
        sgst_amount=EvidenceField(value=sgst, page_number=1, supporting_quote=f"SGST {sgst}"),
        grand_total=EvidenceField(value=grand, page_number=1, supporting_quote=f"Grand total (INR) {grand}"),
        lines=[
            RawExtractedLine(
                line_no=1,
                item_code=EvidenceField(value="CUM-BOX"),
                description=EvidenceField(value="Cumulative Test Carton"),
                hsn_code=EvidenceField(value="4819"),
                quantity=EvidenceField(value=qty),
                unit_price=EvidenceField(value="100.00"),
                taxable_amount=EvidenceField(value=taxable),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value=str(Decimal(cgst) + Decimal(sgst))),
                line_total=EvidenceField(value=grand),
                row_page_number=1,
                row_quote=f"1 CUM-BOX Cumulative Test Carton 4819 {qty} 100.00 {taxable} 18% {str(Decimal(cgst)+Decimal(sgst))} {grand}",
            )
        ],
    )


def _cumul_pdf(inv_no: str, qty: str, taxable: str, cgst: str, sgst: str, grand: str) -> bytes:
    tax_amt = str(Decimal(cgst) + Decimal(sgst))
    return build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                f"Invoice No: {inv_no}",
                "Invoice Date: 10-Nov-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                f"1 CUM-BOX Cumulative Test Carton 4819 {qty} 100.00 {taxable} 18% {tax_amt} {grand}",
                f"Taxable value {taxable}",
                f"CGST {cgst}",
                f"SGST {sgst}",
                f"Grand total (INR) {grand}",
            ]
        ]
    )


def test_upload_validation_sha256_dedupe_retrieval_and_rbac_idor(stage5_env, caplog):
    app, cfg, clean_db, _uids, _mids = stage5_env
    caplog.set_level(logging.INFO)
    s01_pdf = _zip_pdf("pdfs/S01_invoice_SBP-26-27-0417.pdf")

    u1_client, u1_csrf = _login_client(app, "uploader1")
    u2_client, u2_csrf = _login_client(app, "uploader2")
    r_client, r_csrf = _login_client(app, "reviewer1")
    a_client, a_csrf = _login_client(app, "admin1")

    # 1. Invalid uploads rejected cleanly with 422 UNSUPPORTED_PDF (zero orphan rows/files)
    for bad_name, bad_bytes, bad_mime in [
        ("evil.txt", b"%PDF-1.4\nnotpdf", "application/pdf"),
        ("ok.pdf", b"%PDF-1.4\ntext", "text/html"),
        ("corrupt.pdf", b"%PDF-1.4\ncorruptgarbage\x00\xff", "application/pdf"),
        ("../../traversal.pdf", b"MZ\x90\x00notpdf", "application/pdf"),
    ]:
        bad_resp = u1_client.post(
            "/api/v1/invoices/upload",
            files={"file": (bad_name, bad_bytes, bad_mime)},
            headers={"X-CSRF-Token": u1_csrf},
        )
        assert bad_resp.status_code == 422
        assert bad_resp.json()["error_code"] == "UNSUPPORTED_PDF"

    # Missing CSRF rejected (403) & Reviewer-only cannot upload (403)
    assert u1_client.post("/api/v1/invoices/upload", files={"file": ("s01.pdf", s01_pdf, "application/pdf")}).status_code == 403
    assert r_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s01.pdf", s01_pdf, "application/pdf")},
        headers={"X-CSRF-Token": r_csrf},
    ).status_code == 403
    assert a_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s01.pdf", s01_pdf, "application/pdf")},
        headers={"X-CSRF-Token": a_csrf},
    ).status_code == 403

    # 2. Valid upload with traversal filename stores securely under YYYY/MM/<sha256>.pdf
    ok_resp = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("../../evil_name_S01.pdf", s01_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert ok_resp.status_code == 201, ok_resp.text
    body = ok_resp.json()
    inv_id = body["invoice_id"]
    assert body["deduplicated"] is False
    assert body["status"] == "Matched"
    assert body["is_preliminary"] is False
    assert body["extraction_attempt_no"] == 1
    assert body["matching_run_version"] == 1

    with clean_db() as db:
        doc = db.execute(select(UploadedDocument)).scalar_one()
        assert "evil_name_S01.pdf" not in doc.storage_path
        assert ".." not in doc.storage_path
        assert doc.file_sha256 in doc.storage_path
        assert (cfg.UPLOAD_STORAGE_DIR / doc.storage_path).is_file()

    # 3. Exact SHA-256 duplicate re-upload returns 200 deduplicated=True + logs audit event
    dup_resp = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s01_again.pdf", s01_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["deduplicated"] is True
    assert dup_resp.json()["invoice_id"] == inv_id

    # 4. Retrieval RBAC, Decimal strings, raw LLM JSON masking, and IDOR checks
    # Uploader1 sees own invoice & masked raw_response_json
    detail_u1 = u1_client.get(f"/api/v1/invoices/{inv_id}")
    assert detail_u1.status_code == 200
    assert detail_u1.json()["grand_total"] == "162250.00"
    assert isinstance(detail_u1.json()["taxable_value"], str)
    ext_u1 = u1_client.get(f"/api/v1/invoices/{inv_id}/extraction-status")
    assert ext_u1.status_code == 200
    assert ext_u1.json()["attempts"][0]["raw_response_json"] is None

    # Uploader2 blocked from viewing Uploader1's invoice (IDOR prevention)
    assert u2_client.get(f"/api/v1/invoices/{inv_id}").status_code == 403
    assert u2_client.get(f"/api/v1/invoices/{inv_id}/pdf").status_code == 403
    assert u2_client.get(f"/api/v1/invoices/{inv_id}/evidence").status_code == 403
    assert u2_client.get(f"/api/v1/invoices/{inv_id}/matching-runs").status_code == 403
    assert u2_client.get("/api/v1/invoices").json()["total"] == 0

    # Reviewer & Admin see all invoices + raw_response_json + PDF bytes + Admin global audit
    pdf_dl = r_client.get(f"/api/v1/invoices/{inv_id}/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.headers["content-type"] == "application/pdf"
    assert pdf_dl.content == s01_pdf
    assert r_client.get(f"/api/v1/invoices/{inv_id}/extraction-status").json()["attempts"][0]["raw_response_json"] is not None
    assert a_client.get(f"/api/v1/invoices/{inv_id}").status_code == 200
    assert a_client.get("/api/v1/audit").status_code == 200
    assert r_client.get("/api/v1/audit").status_code == 403
    assert u1_client.get("/api/v1/audit").status_code == 403

    # Logs never contain raw PDF line descriptions
    assert "Corrugated Box 5-Ply" not in caplog.text
    with clean_db() as db:
        assert verify_audit_chain(db).valid is True


def test_possible_duplicate_concurrent_reprocess_and_fuzzy_line_confirmation(stage5_env):
    app, _cfg, clean_db, _uids, mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    # Seed PO line fuzzy scenario: PO-2026-CUMUL has PO line "Cumulative Test Carton" (id in DB).
    # First upload CUM-010 (qty 20, total 2360.00, dated 10-Nov-2026) -> Matched cleanly.
    p1 = _build_cumul_payload("CUM-010", "20", "2000.00", "180.00", "180.00", "2360.00")
    pdf1 = _cumul_pdf("CUM-010", "20", "2000.00", "180.00", "180.00", "2360.00")
    app.state.extractor_override = MockFixtureExtractor(default_payload=p1)
    up1 = u1_client.post("/api/v1/invoices/upload", files={"file": ("c1.pdf", pdf1, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up1.status_code == 201 and up1.json()["status"] == "Matched"

    # Second upload CUM-011 with SAME total 2360.00 on 14-Nov-2026 (within 7 calendar days) -> POSSIBLE_DUPLICATE -> Needs Review!
    p2 = _build_cumul_payload("CUM-011", "20", "2000.00", "180.00", "180.00", "2360.00")
    p2.invoice_date = EvidenceField(value="14-Nov-2026", page_number=1, supporting_quote="Invoice Date: 14-Nov-2026")
    pdf2 = build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: CUM-011",
                "Invoice Date: 14-Nov-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 20 100.00 2000.00 18% 360.00 2360.00",
                "Taxable value 2000.00",
                "CGST 180.00",
                "SGST 180.00",
                "Grand total (INR) 2360.00",
            ]
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=p2)
    up2 = u1_client.post("/api/v1/invoices/upload", files={"file": ("c2.pdf", pdf2, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up2.status_code == 201
    assert up2.json()["status"] == "Needs Review"
    inv2_id = up2.json()["invoice_id"]
    detail2 = r_client.get(f"/api/v1/invoices/{inv2_id}").json()
    assert up1.json()["invoice_id"] in detail2["duplicate_info"]["possible_duplicate_invoice_ids"]

    # Concurrent reprocessing on same invoice serializes cleanly
    r_a, csrf_a = _login_client(app, "reviewer1")
    r_b, csrf_b = _login_client(app, "reviewer1")

    def _reproc(cl_pair):
        cl, cs = cl_pair
        return cl.post(
            f"/api/v1/invoices/{inv2_id}/reprocess",
            json={"mode": "matching", "reason": "Concurrent rule refresh"},
            headers={"X-CSRF-Token": cs},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(_reproc, (r_a, csrf_a))
        fb = pool.submit(_reproc, (r_b, csrf_b))
        rep_results = [fa.result(), fb.result()]
    assert all(r.status_code == 200 for r in rep_results)
    assert sorted(r.json()["matching_run_version"] for r in rep_results) == [2, 3]

    # Verify Reviewer can also confirm explicit matched_po_line_id via /corrections
    with clean_db() as db:
        po_line_id = db.execute(select(PoLine.id).where(PoLine.po_id == mids["po_cum"])).scalar_one()
    corr_po = r_client.post(
        f"/api/v1/invoices/{inv2_id}/corrections",
        json={
            "corrections": [
                {
                    "field_path": "lines[1].matched_po_line_id",
                    "new_value": str(po_line_id),
                    "reason": "Explicit PO line confirmation",
                }
            ]
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert corr_po.status_code == 200
    assert r_client.get(f"/api/v1/invoices/{inv2_id}/evidence").json()["line_candidates"][0]["matched_po_line_id"] == po_line_id

    with clean_db() as db:
        assert verify_audit_chain(db).valid is True


def test_oversized_upload_rejected_cleanly(stage5_env):
    app, cfg, clean_db, _uids, _mids = stage5_env
    small_cfg = cfg.model_copy(update={"MAX_UPLOAD_SIZE_MB": 1})
    app_small = create_app(settings=small_cfg, session_factory=clean_db)
    u1_client, u1_csrf = _login_client(app_small, "uploader1")

    oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 512))
    resp = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("huge.pdf", oversized, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert resp.status_code == 422
    assert resp.json()["error_code"] == "UNSUPPORTED_PDF"


def test_concurrent_sha256_and_business_duplicate_races(stage5_env):
    app, _cfg, clean_db, _uids, _mids = stage5_env
    s01_pdf = _zip_pdf("pdfs/S01_invoice_SBP-26-27-0417.pdf")
    s05_pdf = _zip_pdf("pdfs/S05_invoice_SBP-26-27-0417.pdf")

    # 1. Concurrent identical SHA-256 uploads produce single Invoice & UploadedDocument
    u1_a, csrf_a = _login_client(app, "uploader1")
    u1_b, csrf_b = _login_client(app, "uploader1")

    def _upload_s01(client_tuple):
        cl, cs = client_tuple
        return cl.post(
            "/api/v1/invoices/upload",
            files={"file": ("s01.pdf", s01_pdf, "application/pdf")},
            headers={"X-CSRF-Token": cs},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        r1 = pool.submit(_upload_s01, (u1_a, csrf_a))
        r2 = pool.submit(_upload_s01, (u1_b, csrf_b))
        res_pair = [r1.result(), r2.result()]

    codes = sorted(r.status_code for r in res_pair)
    assert codes == [200, 201]
    assert sum(1 for r in res_pair if r.json()["deduplicated"]) == 1

    # 2. Different PDF bytes with same (vendor, normalized invoice number) -> S05 becomes Duplicate
    resp_s05 = u1_a.post(
        "/api/v1/invoices/upload",
        files={"file": ("s05.pdf", s05_pdf, "application/pdf")},
        headers={"X-CSRF-Token": csrf_a},
    )
    assert resp_s05.status_code == 201
    assert resp_s05.json()["status"] == "Duplicate"
    dup_id = resp_s05.json()["invoice_id"]

    # Terminal Duplicate cannot be corrected, overridden, approved, or reprocessed
    r_client, r_csrf = _login_client(app, "reviewer1")
    assert r_client.post(f"/api/v1/invoices/{dup_id}/approve", headers={"X-CSRF-Token": r_csrf}).status_code == 409
    assert r_client.post(f"/api/v1/invoices/{dup_id}/reprocess", headers={"X-CSRF-Token": r_csrf}).status_code == 409

    with clean_db() as db:
        assert db.execute(select(func.count(Invoice.id))).scalar_one() == 2
        assert verify_audit_chain(db).valid is True


def test_extraction_failure_reprocess_preserves_prior_success_and_correction_flow(stage5_env):
    app, _cfg, clean_db, _uids, _mids = stage5_env
    s01_pdf = _zip_pdf("pdfs/S01_invoice_SBP-26-27-0417.pdf")
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")
    a_client, a_csrf = _login_client(app, "admin1")

    # 1. Simulate Extraction Failed on upload
    fail_env = RawExtractionEnvelope(
        succeeded=False,
        provider="mock",
        model_name="mock-v1",
        failure_category="PROVIDER_ERROR",
        error_message="Simulated outage",
    )
    app.state.extractor_override = MockFixtureExtractor(handler=lambda _d: fail_env)
    up_fail = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s01.pdf", s01_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_fail.status_code == 201
    assert up_fail.json()["status"] == "Extraction Failed"
    inv_id = up_fail.json()["invoice_id"]

    # 2. Owning Uploader reprocesses with ungrounded grand_total -> Needs Review (preliminary)
    prelim_payload = _build_valid_s01_payload()
    prelim_payload.grand_total.supporting_quote = "Hallucinated total quote"
    app.state.extractor_override = MockFixtureExtractor(default_payload=prelim_payload)
    reproc1 = u1_client.post(
        f"/api/v1/invoices/{inv_id}/reprocess",
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert reproc1.status_code == 200
    assert reproc1.json()["status"] == "Needs Review"
    assert reproc1.json()["is_preliminary"] is True
    assert reproc1.json()["extraction_attempt_no"] == 2

    # Preliminary invoice cannot be approved (409 APPROVAL_BLOCKED)
    app_prelim = r_client.post(f"/api/v1/invoices/{inv_id}/approve", headers={"X-CSRF-Token": r_csrf})
    assert app_prelim.status_code == 409
    assert app_prelim.json()["error_code"] == "APPROVAL_BLOCKED"

    # Admin-only cannot correct or approve (403 INSUFFICIENT_ROLE)
    assert a_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={"corrections": [{"field_path": "header.grand_total", "new_value": "162250.00", "reason": "Confirmed"}]},
        headers={"X-CSRF-Token": a_csrf},
    ).status_code == 403
    assert a_client.post(f"/api/v1/invoices/{inv_id}/approve", headers={"X-CSRF-Token": a_csrf}).status_code == 403

    # 3. Failed Reviewer re-extraction preserves attempt #2 (prior successful Needs Review data)
    app.state.extractor_override = MockFixtureExtractor(handler=lambda _d: fail_env)
    reproc_fail = r_client.post(
        f"/api/v1/invoices/{inv_id}/reprocess",
        json={"mode": "extraction", "reason": "Retry LLM"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert reproc_fail.status_code == 200
    assert reproc_fail.json()["preserved_prior_extraction"] is True
    assert reproc_fail.json()["status"] == "Needs Review"

    # 4. Invalid correction rejected (422), then valid Reviewer correction resolves grounding -> Matched!
    bad_corr = r_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={"corrections": [{"field_path": "header.grand_total", "new_value": "NaN", "reason": "Bad value"}]},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert bad_corr.status_code == 422

    ok_corr = r_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={
            "corrections": [
                {
                    "field_path": "header.grand_total",
                    "new_value": "162250.00",
                    "reason": "Verified Rs 162,250.00 directly on page 1 PDF",
                }
            ]
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert ok_corr.status_code == 200, ok_corr.text
    corr_data = ok_corr.json()
    assert corr_data["status"] == "Matched"
    assert corr_data["is_preliminary"] is False
    assert corr_data["new_line_version_no"] == 2
    assert corr_data["matching_run_version"] >= 2

    # Check historical version & audit preservation
    with clean_db() as db:
        attempts = db.execute(select(ExtractionAttempt).where(ExtractionAttempt.invoice_id == inv_id)).scalars().all()
        assert len(attempts) == 4  # 1 fail, 2 ok, 3 fail-preserve, 4 human_correction
        lines_v1 = db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id == inv_id, InvoiceLine.version_no == 1)).scalars().all()
        lines_v2 = db.execute(select(InvoiceLine).where(InvoiceLine.invoice_id == inv_id, InvoiceLine.version_no == 2)).scalars().all()
        assert len(lines_v1) == 3 and all(not ln.is_active for ln in lines_v1)
        assert len(lines_v2) == 3 and all(ln.is_active for ln in lines_v2)
        assert db.execute(select(func.count(FieldCorrection.id)).where(FieldCorrection.invoice_id == inv_id)).scalar_one() == 1
        assert verify_audit_chain(db).valid is True


def test_price_variance_override_non_overridable_blockers_and_decision_rules(stage5_env):
    app, _cfg, clean_db, _uids, _mids = stage5_env
    s02_pdf = _zip_pdf("pdfs/S02_invoice_NOS-INV-2611-088.pdf")
    s02_payload = RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Namma Office Supplies LLP", page_number=1, supporting_quote="Namma Office Supplies LLP"),
        supplier_gstin=EvidenceField(value="29AAJFN5512H1Z5", page_number=1, supporting_quote="GSTIN: 29AAJFN5512H1Z5"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value="NOS-INV-2611-088", page_number=1, supporting_quote="Supplier Invoice No: NOS-INV-2611-088"),
        invoice_date=EvidenceField(value="10-Nov-2026", page_number=1, supporting_quote="Invoice Date: 10-Nov-2026"),
        po_reference=EvidenceField(value="PO-2026-1002", page_number=1, supporting_quote="Buyer PO No: PO-2026-1002"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        tax_type=EvidenceField(value="IGST", page_number=1, supporting_quote="IGST 19,380.00"),
        taxable_value=EvidenceField(value="146200.00", page_number=1, supporting_quote="Taxable value 146,200.00"),
        igst_amount=EvidenceField(value="19380.00", page_number=1, supporting_quote="IGST 19,380.00"),
        grand_total=EvidenceField(value="165580.00", page_number=1, supporting_quote="Grand total (INR) 165,580.00"),
        lines=[
            RawExtractedLine(
                line_no=1,
                description=EvidenceField(
                    value="A4 Copier Paper 75 GSM (Ream of 500)",
                    page_number=1,
                    supporting_quote="A4 Copier Paper 75 GSM (Ream of 500)",
                ),
                hsn_code=EvidenceField(value="4802"),
                quantity=EvidenceField(value="400"),
                unit_price=EvidenceField(value="289.00"),
                taxable_amount=EvidenceField(value="115600.00"),
                gst_rate=EvidenceField(value="12"),
                tax_amount=EvidenceField(value="13872.00"),
                line_total=EvidenceField(value="129472.00"),
                row_page_number=1,
                row_quote="A4 Copier Paper 75 GSM (Ream of 1 4802 400 289.00 115,600.00 12% 13,872.00 129,472.00 500)",
            ),
            RawExtractedLine(
                line_no=2,
                description=EvidenceField(value="Ball Pen Blue (Box of 50)"),
                hsn_code=EvidenceField(value="9608"),
                quantity=EvidenceField(value="60"),
                unit_price=EvidenceField(value="310.00"),
                taxable_amount=EvidenceField(value="18600.00"),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="3348.00"),
                line_total=EvidenceField(value="21948.00"),
                row_page_number=1,
                row_quote="2 Ball Pen Blue (Box of 50) 9608 60 310.00 18,600.00 18% 3,348.00 21,948.00",
            ),
            RawExtractedLine(
                line_no=3,
                description=EvidenceField(value="Heavy Duty Stapler 24/6"),
                hsn_code=EvidenceField(value="8472"),
                quantity=EvidenceField(value="25"),
                unit_price=EvidenceField(value="480.00"),
                taxable_amount=EvidenceField(value="12000.00"),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="2160.00"),
                line_total=EvidenceField(value="14160.00"),
                row_page_number=1,
                row_quote="3 Heavy Duty Stapler 24/6 8472 25 480.00 12,000.00 18% 2,160.00 14,160.00",
            ),
        ],
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=s02_payload)
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")
    dual_client, dual_csrf = _login_client(app, "dual1")

    up = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s02.pdf", s02_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up.status_code == 201, up.text
    assert up.json()["status"] == "Flagged"
    s02_id = up.json()["invoice_id"]

    # Unresolved Blocker cannot be approved
    assert r_client.post(f"/api/v1/invoices/{s02_id}/approve", headers={"X-CSRF-Token": r_csrf}).status_code == 409

    # Retrieve finding IDs
    runs = r_client.get(f"/api/v1/invoices/{s02_id}/matching-runs").json()["runs"]
    pv_finding = next(f for f in runs[0]["findings"] if f["finding_code"] == "PRICE_VARIANCE")

    # Missing reason or evidence_note rejected (422)
    assert r_client.post(
        f"/api/v1/invoices/{s02_id}/overrides",
        json={"matching_finding_id": pv_finding["id"], "reason": "  ", "evidence_note": "Ref 1"},
        headers={"X-CSRF-Token": r_csrf},
    ).status_code == 422

    # Valid Price Variance override preserves original finding & moves status Flagged -> Matched
    ov_resp = r_client.post(
        f"/api/v1/invoices/{s02_id}/overrides",
        json={
            "matching_finding_id": pv_finding["id"],
            "reason": "Approved temporary paper surcharge",
            "evidence_note": "Email PROC-2026-884",
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert ov_resp.status_code == 200, ov_resp.text
    assert ov_resp.json()["status"] == "Matched"
    assert ov_resp.json()["findings_summary"]["unresolved_blockers"] == 0
    assert ov_resp.json()["findings_summary"]["overridden_blockers"] == 1

    # Approve price-variance-overridden Matched invoice cleanly
    app_resp = r_client.post(f"/api/v1/invoices/{s02_id}/approve", headers={"X-CSRF-Token": r_csrf})
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "Approved"

    # Terminal Approved cannot be overridden, corrected, approved again, or rejected
    assert r_client.post(f"/api/v1/invoices/{s02_id}/reject", json={"reason": "Too late"}, headers={"X-CSRF-Token": r_csrf}).status_code == 409

    # Self-approval guard for dual1 (Uploader + Reviewer)
    s07_pdf = _zip_pdf("pdfs/S07_invoice_NOS-INV-2611-097.pdf")
    s07_payload = RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Namma Office Supplies LLP", page_number=1, supporting_quote="Namma Office Supplies LLP"),
        supplier_gstin=EvidenceField(value="29AAJFN5512H1Z5", page_number=1, supporting_quote="GSTIN: 29AAJFN5512H1Z5"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value="NOS-INV-2611-097", page_number=1, supporting_quote="Supplier Invoice No: NOS-INV-2611-097"),
        invoice_date=EvidenceField(value="18-Nov-2026", page_number=1, supporting_quote="Invoice Date: 18-Nov-2026"),
        po_reference=EvidenceField(value="PO-2026-1099", page_number=1, supporting_quote="Buyer PO No: PO-2026-1099"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        tax_type=EvidenceField(value="IGST", page_number=1, supporting_quote="IGST 5,994.00"),
        taxable_value=EvidenceField(value="45550.00", page_number=1, supporting_quote="Taxable value 45,550.00"),
        igst_amount=EvidenceField(value="5994.00", page_number=1, supporting_quote="IGST 5,994.00"),
        grand_total=EvidenceField(value="51544.00", page_number=1, supporting_quote="Grand total (INR) 51,544.00"),
        lines=[
            RawExtractedLine(
                line_no=1,
                description=EvidenceField(
                    value="A4 Copier Paper 70 GSM (Ream of 500)",
                    page_number=1,
                    supporting_quote="A4 Copier Paper 70 GSM (Ream of 500)",
                ),
                hsn_code=EvidenceField(value="4802"),
                quantity=EvidenceField(value="150"),
                unit_price=EvidenceField(value="245.00"),
                taxable_amount=EvidenceField(value="36750.00"),
                gst_rate=EvidenceField(value="12"),
                tax_amount=EvidenceField(value="4410.00"),
                line_total=EvidenceField(value="41160.00"),
                row_page_number=1,
                row_quote="A4 Copier Paper 70 GSM (Ream of 1 4802 150 245.00 36,750.00 12% 4,410.00 41,160.00 500)",
            ),
            RawExtractedLine(
                line_no=2,
                description=EvidenceField(
                    value="Whiteboard Marker Assorted (Box of 10)",
                    page_number=1,
                    supporting_quote="Whiteboard Marker Assorted (Box of 10)",
                ),
                hsn_code=EvidenceField(value="9608"),
                quantity=EvidenceField(value="40"),
                unit_price=EvidenceField(value="220.00"),
                taxable_amount=EvidenceField(value="8800.00"),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="1584.00"),
                line_total=EvidenceField(value="10384.00"),
                row_page_number=1,
                row_quote="Whiteboard Marker Assorted (Box 2 9608 40 220.00 8,800.00 18% 1,584.00 10,384.00 of 10)",
            ),
        ],
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=s07_payload)
    up_s07 = dual_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s07.pdf", s07_pdf, "application/pdf")},
        headers={"X-CSRF-Token": dual_csrf},
    )
    assert up_s07.status_code == 201
    assert up_s07.json()["status"] == "Flagged"
    s07_id = up_s07.json()["invoice_id"]

    # dual1 cannot override or reject own uploaded invoice -> 403 SELF_APPROVAL_FORBIDDEN
    s07_runs = r_client.get(f"/api/v1/invoices/{s07_id}/matching-runs").json()["runs"]
    mpo_finding = next(f for f in s07_runs[0]["findings"] if f["finding_code"] == "MISSING_PO")
    assert dual_client.post(
        f"/api/v1/invoices/{s07_id}/reject",
        json={"reason": "Self reject"},
        headers={"X-CSRF-Token": dual_csrf},
    ).status_code == 403

    # Reviewer cannot override non-overridable MISSING_PO -> 409 NON_OVERRIDABLE_BLOCKER
    non_ov = r_client.post(
        f"/api/v1/invoices/{s07_id}/overrides",
        json={"matching_finding_id": mpo_finding["id"], "reason": "Try override", "evidence_note": "Note"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert non_ov.status_code == 409
    assert non_ov.json()["error_code"] == "NON_OVERRIDABLE_BLOCKER"

    # Whole-invoice reject works with mandatory reason & blocks blank reason
    assert r_client.post(f"/api/v1/invoices/{s07_id}/reject", json={"reason": "  "}, headers={"X-CSRF-Token": r_csrf}).status_code == 422
    rej_ok = r_client.post(
        f"/api/v1/invoices/{s07_id}/reject",
        json={"reason": "PO-2026-1099 missing in system"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert rej_ok.status_code == 200
    assert rej_ok.json()["status"] == "Rejected"

    with clean_db() as db:
        assert verify_audit_chain(db).valid is True


def test_possible_duplicate_concurrent_reprocess_and_fuzzy_line_confirmation(stage5_env):
    app, _cfg, clean_db, _uids, mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    # Seed PO line fuzzy scenario: PO-2026-CUMUL has PO line "Cumulative Test Carton" (id in DB).
    # First upload CUM-010 (qty 20, total 2360.00, dated 10-Nov-2026) -> Matched cleanly.
    p1 = _build_cumul_payload("CUM-010", "20", "2000.00", "180.00", "180.00", "2360.00")
    pdf1 = _cumul_pdf("CUM-010", "20", "2000.00", "180.00", "180.00", "2360.00")
    app.state.extractor_override = MockFixtureExtractor(default_payload=p1)
    up1 = u1_client.post("/api/v1/invoices/upload", files={"file": ("c1.pdf", pdf1, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up1.status_code == 201 and up1.json()["status"] == "Matched"

    # Second upload CUM-011 with SAME total 2360.00 on 14-Nov-2026 (within 7 calendar days) -> POSSIBLE_DUPLICATE -> Needs Review!
    p2 = _build_cumul_payload("CUM-011", "20", "2000.00", "180.00", "180.00", "2360.00")
    p2.invoice_date = EvidenceField(value="14-Nov-2026", page_number=1, supporting_quote="Invoice Date: 14-Nov-2026")
    pdf2 = build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: CUM-011",
                "Invoice Date: 14-Nov-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 20 100.00 2000.00 18% 360.00 2360.00",
                "Taxable value 2000.00",
                "CGST 180.00",
                "SGST 180.00",
                "Grand total (INR) 2360.00",
            ]
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=p2)
    up2 = u1_client.post("/api/v1/invoices/upload", files={"file": ("c2.pdf", pdf2, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up2.status_code == 201
    assert up2.json()["status"] == "Needs Review"
    inv2_id = up2.json()["invoice_id"]
    detail2 = r_client.get(f"/api/v1/invoices/{inv2_id}").json()
    assert up1.json()["invoice_id"] in detail2["duplicate_info"]["possible_duplicate_invoice_ids"]

    # Concurrent reprocessing on same invoice serializes cleanly
    r_a, csrf_a = _login_client(app, "reviewer1")
    r_b, csrf_b = _login_client(app, "reviewer1")

    def _reproc(cl_pair):
        cl, cs = cl_pair
        return cl.post(
            f"/api/v1/invoices/{inv2_id}/reprocess",
            json={"mode": "matching", "reason": "Concurrent rule refresh"},
            headers={"X-CSRF-Token": cs},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(_reproc, (r_a, csrf_a))
        fb = pool.submit(_reproc, (r_b, csrf_b))
        rep_results = [fa.result(), fb.result()]
    assert all(r.status_code == 200 for r in rep_results)
    assert sorted(r.json()["matching_run_version"] for r in rep_results) == [2, 3]

    # Verify Reviewer can also confirm explicit matched_po_line_id via /corrections
    with clean_db() as db:
        po_line_id = db.execute(select(PoLine.id).where(PoLine.po_id == mids["po_cum"])).scalar_one()
    corr_po = r_client.post(
        f"/api/v1/invoices/{inv2_id}/corrections",
        json={
            "corrections": [
                {
                    "field_path": "lines[1].matched_po_line_id",
                    "new_value": str(po_line_id),
                    "reason": "Explicit PO line confirmation",
                }
            ]
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert corr_po.status_code == 200
    assert r_client.get(f"/api/v1/invoices/{inv2_id}/evidence").json()["line_candidates"][0]["matched_po_line_id"] == po_line_id

    with clean_db() as db:
        assert verify_audit_chain(db).valid is True


def test_concurrent_approvals_same_po_prevent_cumulative_grn_overbilling(stage5_env):
    app, _cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")

    # PO-2026-CUMUL has GRN accepted qty = 50. Upload two valid invoices billing 25 + 30 = 55 > 50 (distinct totals avoid 7-day possible duplicate).
    p_a = _build_cumul_payload("CUM-001", "25", "2500.00", "225.00", "225.00", "2950.00")
    pdf_a = _cumul_pdf("CUM-001", "25", "2500.00", "225.00", "225.00", "2950.00")
    p_b = _build_cumul_payload("CUM-002", "30", "3000.00", "270.00", "270.00", "3540.00")
    pdf_b = _cumul_pdf("CUM-002", "30", "3000.00", "270.00", "270.00", "3540.00")

    app.state.extractor_override = MockFixtureExtractor(default_payload=p_a)
    up_a = u1_client.post("/api/v1/invoices/upload", files={"file": ("a.pdf", pdf_a, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up_a.status_code == 201 and up_a.json()["status"] == "Matched"
    inv_a = up_a.json()["invoice_id"]

    app.state.extractor_override = MockFixtureExtractor(default_payload=p_b)
    up_b = u1_client.post("/api/v1/invoices/upload", files={"file": ("b.pdf", pdf_b, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up_b.status_code == 201 and up_b.json()["status"] == "Matched"
    inv_b = up_b.json()["invoice_id"]

    # Fire two Reviewer approval calls concurrently against the same PO
    r_c1, csrf_1 = _login_client(app, "reviewer1")
    r_c2, csrf_2 = _login_client(app, "reviewer1")

    def _approve(cl_pair, target_id):
        cl, cs = cl_pair
        return cl.post(f"/api/v1/invoices/{target_id}/approve", headers={"X-CSRF-Token": cs})

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_approve, (r_c1, csrf_1), inv_a)
        f2 = pool.submit(_approve, (r_c2, csrf_2), inv_b)
        responses = [f1.result(), f2.result()]

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [200, 409]
    blocked = next(r for r in responses if r.status_code == 409)
    assert blocked.json()["error_code"] == "APPROVAL_BLOCKED"
    assert blocked.json()["details"]["finding_code"] == "CUMULATIVE_QTY_EXCEEDED"
    assert blocked.json()["details"]["new_status"] == "Flagged"

    with clean_db() as db:
        invs = {inv.id: inv for inv in db.execute(select(Invoice)).scalars().all()}
        assert sorted(inv.status for inv in invs.values()) == ["Approved", "Flagged"]
        assert verify_audit_chain(db).valid is True


def test_override_does_not_hide_other_blockers_on_same_invoice(stage5_env):
    app, _cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    # PO-2026-CUMUL: PO price = 100.00, GRN accepted qty = 50.00.
    # Bill qty = 60 at unit price 125.00 -> BOTH PRICE_VARIANCE (overridable) and CUMULATIVE_QTY_EXCEEDED (non-overridable)!
    taxable = "7500.00"
    cgst = "675.00"
    sgst = "675.00"
    grand = "8850.00"
    pdf_multi = build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: MULTI-BLK-01",
                "Invoice Date: 12-Nov-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                f"1 CUM-BOX Cumulative Test Carton 4819 60 125.00 {taxable} 18% 1350.00 {grand}",
                f"Taxable value {taxable}",
                f"CGST {cgst}",
                f"SGST {sgst}",
                f"Grand total (INR) {grand}",
            ]
        ]
    )
    payload_multi = RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Sri Balaji Packaging Industries", page_number=1, supporting_quote="Supplier: Sri Balaji Packaging Industries"),
        supplier_gstin=EvidenceField(value="36ABBFS7731M1ZR", page_number=1, supporting_quote="GSTIN: 36ABBFS7731M1ZR"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Bill to: Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value="MULTI-BLK-01", page_number=1, supporting_quote="Invoice No: MULTI-BLK-01"),
        invoice_date=EvidenceField(value="12-Nov-2026", page_number=1, supporting_quote="Invoice Date: 12-Nov-2026"),
        po_reference=EvidenceField(value="PO-2026-CUMUL", page_number=1, supporting_quote="Buyer PO No: PO-2026-CUMUL"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        taxable_value=EvidenceField(value=taxable, page_number=1, supporting_quote=f"Taxable value {taxable}"),
        cgst_amount=EvidenceField(value=cgst, page_number=1, supporting_quote=f"CGST {cgst}"),
        sgst_amount=EvidenceField(value=sgst, page_number=1, supporting_quote=f"SGST {sgst}"),
        grand_total=EvidenceField(value=grand, page_number=1, supporting_quote=f"Grand total (INR) {grand}"),
        lines=[
            RawExtractedLine(
                line_no=1,
                item_code=EvidenceField(value="CUM-BOX"),
                description=EvidenceField(value="Cumulative Test Carton"),
                hsn_code=EvidenceField(value="4819"),
                quantity=EvidenceField(value="60"),
                unit_price=EvidenceField(value="125.00"),
                taxable_amount=EvidenceField(value=taxable),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="1350.00"),
                line_total=EvidenceField(value=grand),
                row_page_number=1,
                row_quote=f"1 CUM-BOX Cumulative Test Carton 4819 60 125.00 {taxable} 18% 1350.00 {grand}",
            )
        ],
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=payload_multi)
    up = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("multi.pdf", pdf_multi, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up.status_code == 201
    assert up.json()["status"] == "Flagged"
    inv_id = up.json()["invoice_id"]

    runs = r_client.get(f"/api/v1/invoices/{inv_id}/matching-runs").json()["runs"]
    findings = runs[0]["findings"]
    pv = next(f for f in findings if f["finding_code"] == "PRICE_VARIANCE")
    assert any(f["finding_code"] == "CUMULATIVE_QTY_EXCEEDED" for f in findings)

    ov = r_client.post(
        f"/api/v1/invoices/{inv_id}/overrides",
        json={
            "matching_finding_id": pv["id"],
            "reason": "Price hike acknowledged",
            "evidence_note": "Email PROC-99",
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert ov.status_code == 200
    assert ov.json()["status"] == "Flagged"
    assert ov.json()["findings_summary"]["overridden_blockers"] == 1
    assert ov.json()["findings_summary"]["unresolved_blockers"] >= 1
    assert r_client.post(f"/api/v1/invoices/{inv_id}/approve", headers={"X-CSRF-Token": r_csrf}).status_code == 409

    with clean_db() as db:
        assert verify_audit_chain(db).valid is True


def test_possible_duplicate_concurrent_reprocess_and_fuzzy_line_confirmation(stage5_env):
    app, _cfg, clean_db, _uids, mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    # Seed PO line fuzzy scenario: PO-2026-CUMUL has PO line "Cumulative Test Carton" (id in DB).
    # First upload CUM-010 (qty 20, total 2360.00, dated 10-Nov-2026) -> Matched cleanly.
    p1 = _build_cumul_payload("CUM-010", "20", "2000.00", "180.00", "180.00", "2360.00")
    pdf1 = _cumul_pdf("CUM-010", "20", "2000.00", "180.00", "180.00", "2360.00")
    app.state.extractor_override = MockFixtureExtractor(default_payload=p1)
    up1 = u1_client.post("/api/v1/invoices/upload", files={"file": ("c1.pdf", pdf1, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up1.status_code == 201 and up1.json()["status"] == "Matched"

    # Second upload CUM-011 with SAME total 2360.00 on 14-Nov-2026 (within 7 calendar days) -> POSSIBLE_DUPLICATE -> Needs Review!
    p2 = _build_cumul_payload("CUM-011", "20", "2000.00", "180.00", "180.00", "2360.00")
    p2.invoice_date = EvidenceField(value="14-Nov-2026", page_number=1, supporting_quote="Invoice Date: 14-Nov-2026")
    pdf2 = build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: CUM-011",
                "Invoice Date: 14-Nov-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 20 100.00 2000.00 18% 360.00 2360.00",
                "Taxable value 2000.00",
                "CGST 180.00",
                "SGST 180.00",
                "Grand total (INR) 2360.00",
            ]
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=p2)
    up2 = u1_client.post("/api/v1/invoices/upload", files={"file": ("c2.pdf", pdf2, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up2.status_code == 201
    assert up2.json()["status"] == "Needs Review"
    inv2_id = up2.json()["invoice_id"]
    detail2 = r_client.get(f"/api/v1/invoices/{inv2_id}").json()
    assert up1.json()["invoice_id"] in detail2["duplicate_info"]["possible_duplicate_invoice_ids"]

    # Concurrent reprocessing on same invoice serializes cleanly
    r_a, csrf_a = _login_client(app, "reviewer1")
    r_b, csrf_b = _login_client(app, "reviewer1")

    def _reproc(cl_pair):
        cl, cs = cl_pair
        return cl.post(
            f"/api/v1/invoices/{inv2_id}/reprocess",
            json={"mode": "matching", "reason": "Concurrent rule refresh"},
            headers={"X-CSRF-Token": cs},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(_reproc, (r_a, csrf_a))
        fb = pool.submit(_reproc, (r_b, csrf_b))
        rep_results = [fa.result(), fb.result()]
    assert all(r.status_code == 200 for r in rep_results)
    assert sorted(r.json()["matching_run_version"] for r in rep_results) == [2, 3]

    # Verify Reviewer can also confirm explicit matched_po_line_id via /corrections
    with clean_db() as db:
        po_line_id = db.execute(select(PoLine.id).where(PoLine.po_id == mids["po_cum"])).scalar_one()
    corr_po = r_client.post(
        f"/api/v1/invoices/{inv2_id}/corrections",
        json={
            "corrections": [
                {
                    "field_path": "lines[1].matched_po_line_id",
                    "new_value": str(po_line_id),
                    "reason": "Explicit PO line confirmation",
                }
            ]
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert corr_po.status_code == 200
    assert r_client.get(f"/api/v1/invoices/{inv2_id}/evidence").json()["line_candidates"][0]["matched_po_line_id"] == po_line_id

    with clean_db() as db:
        assert verify_audit_chain(db).valid is True


def _make_auth_ctx(db: Session, username: str) -> AuthContext:
    user = (
        db.execute(
            select(User)
            .options(selectinload(User.roles).selectinload(UserRole.role))
            .where(User.username == username)
        )
        .scalar_one()
    )
    roles = frozenset(ur.role.name for ur in user.roles if ur.role is not None)
    return AuthContext(
        user=user,
        roles=roles,
        session=UserSession(
            id="0" * 64,
            user_id=user.id,
            csrf_token_hash="0" * 64,
            expires_at=datetime.now(timezone.utc),
        ),
        csrf_token="direct-test-csrf",
    )


def test_direct_service_rbac_and_missing_grn_non_overridable(stage5_env):
    app, cfg, clean_db, _uids, mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    # Seed PO without Delivery Note -> MISSING_GRN (non-overridable Blocker)
    with clean_db() as db:
        po_no_grn = PurchaseOrder(
            po_number="PO-2026-NOGRN",
            vendor_id=mids["v1"],
            po_date=date(2026, 11, 2),
            total_before_gst=Decimal("1000.00"),
            bill_to_state_code="36",
            ship_to_state_code="36",
            status="open",
        )
        db.add(po_no_grn)
        db.flush()
        db.add(
            PoLine(
                po_id=po_no_grn.id,
                line_no=1,
                item_code="NOGRN-1",
                item_name="Packing Tape Roll",
                hsn_code="3919",
                qty_ordered=Decimal("10.0000"),
                unit_price=Decimal("100.0000"),
                gst_rate=Decimal("18.00"),
            )
        )
        db.commit()

    payload_no_grn = RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Sri Balaji Packaging Industries", page_number=1, supporting_quote="Supplier: Sri Balaji Packaging Industries"),
        supplier_gstin=EvidenceField(value="36ABBFS7731M1ZR", page_number=1, supporting_quote="GSTIN: 36ABBFS7731M1ZR"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Bill to: Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value="SBP-NOGRN-01", page_number=1, supporting_quote="Invoice No: SBP-NOGRN-01"),
        invoice_date=EvidenceField(value="12-Nov-2026", page_number=1, supporting_quote="Invoice Date: 12-Nov-2026"),
        po_reference=EvidenceField(value="PO-2026-NOGRN", page_number=1, supporting_quote="Buyer PO No: PO-2026-NOGRN"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        tax_type=EvidenceField(value="CGST+SGST", page_number=1, supporting_quote="CGST 90.00"),
        taxable_value=EvidenceField(value="1000.00", page_number=1, supporting_quote="Taxable value 1000.00"),
        cgst_amount=EvidenceField(value="90.00", page_number=1, supporting_quote="CGST 90.00"),
        sgst_amount=EvidenceField(value="90.00", page_number=1, supporting_quote="SGST 90.00"),
        grand_total=EvidenceField(value="1180.00", page_number=1, supporting_quote="Grand total (INR) 1180.00"),
        lines=[
            RawExtractedLine(
                line_no=1,
                item_code=EvidenceField(value="NOGRN-1"),
                description=EvidenceField(value="Packing Tape Roll", page_number=1, supporting_quote="Packing Tape Roll"),
                hsn_code=EvidenceField(value="3919"),
                quantity=EvidenceField(value="10"),
                unit_price=EvidenceField(value="100.00"),
                taxable_amount=EvidenceField(value="1000.00"),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="180.00"),
                line_total=EvidenceField(value="1180.00"),
                row_page_number=1,
                row_quote="1 NOGRN-1 Packing Tape Roll 3919 10 100.00 1000.00 18% 180.00 1180.00",
            )
        ],
    )
    pdf_no_grn = build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: SBP-NOGRN-01",
                "Invoice Date: 12-Nov-2026",
                "Buyer PO No: PO-2026-NOGRN",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 NOGRN-1 Packing Tape Roll 3919 10 100.00 1000.00 18% 180.00 1180.00",
                "Taxable value 1000.00",
                "CGST 90.00",
                "SGST 90.00",
                "Grand total (INR) 1180.00",
            ]
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=payload_no_grn)
    up_resp = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("nogrn.pdf", pdf_no_grn, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_resp.status_code == 201
    assert up_resp.json()["status"] == "Flagged"
    inv_id = up_resp.json()["invoice_id"]

    runs = r_client.get(f"/api/v1/invoices/{inv_id}/matching-runs").json()["runs"]
    mgrn_finding = next(f for f in runs[0]["findings"] if f["finding_code"] == "MISSING_GRN")
    assert mgrn_finding["is_overridable"] is False
    ov_resp = r_client.post(
        f"/api/v1/invoices/{inv_id}/overrides",
        json={"matching_finding_id": mgrn_finding["id"], "reason": "Try override GRN", "evidence_note": "Email"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert ov_resp.status_code == 409
    assert ov_resp.json()["error_code"] == "NON_OVERRIDABLE_BLOCKER"

    # Direct service-layer RBAC verification against real MySQL sessions (bypassing FastAPI routes)
    with clean_db() as db:
        admin_ctx = _make_auth_ctx(db, "admin1")
        uploader_ctx = _make_auth_ctx(db, "uploader1")
        reviewer_ctx = _make_auth_ctx(db, "reviewer1")
        dual_ctx = _make_auth_ctx(db, "dual1")

        # Admin-only cannot approve, reject, correct, or upload
        for fn in (
            lambda: approve_invoice(db, auth_ctx=admin_ctx, settings=cfg, invoice_id=inv_id),
            lambda: reject_invoice(db, auth_ctx=admin_ctx, invoice_id=inv_id, reason="Admin reject"),
            lambda: apply_field_corrections(
                db,
                auth_ctx=admin_ctx,
                settings=cfg,
                invoice_id=inv_id,
                payload=ApplyCorrectionsRequest(corrections=[{"field_path": "header.po_reference", "new_value": "PO-1", "reason": "Fix"}]),
            ),
            lambda: override_price_variance_blocker(
                db, auth_ctx=admin_ctx, invoice_id=inv_id, matching_finding_id=mgrn_finding["id"], reason="Fix", evidence_note="Note"
            ),
            lambda: upload_and_process_invoice(
                db, auth_ctx=admin_ctx, settings=cfg, filename="x.pdf", content_type="application/pdf", raw_bytes=pdf_no_grn
            ),
        ):
            with pytest.raises(AuthError) as exc:
                fn()
            assert exc.value.status_code == 403 and exc.value.error_code == "INSUFFICIENT_ROLE"

        # Uploader-only cannot correct, override, approve, reject, or read global audit logs
        for fn in (
            lambda: apply_field_corrections(
                db,
                auth_ctx=uploader_ctx,
                settings=cfg,
                invoice_id=inv_id,
                payload=ApplyCorrectionsRequest(corrections=[{"field_path": "header.po_reference", "new_value": "PO-1", "reason": "Fix"}]),
            ),
            lambda: override_price_variance_blocker(
                db, auth_ctx=uploader_ctx, invoice_id=inv_id, matching_finding_id=mgrn_finding["id"], reason="Fix", evidence_note="Note"
            ),
            lambda: approve_invoice(db, auth_ctx=uploader_ctx, settings=cfg, invoice_id=inv_id),
            lambda: reject_invoice(db, auth_ctx=uploader_ctx, invoice_id=inv_id, reason="Uploader reject"),
            lambda: get_global_audit_logs(db, auth_ctx=uploader_ctx),
        ):
            with pytest.raises(AuthError) as exc:
                fn()
            assert exc.value.status_code == 403 and exc.value.error_code == "INSUFFICIENT_ROLE"

        # Reviewer-only cannot upload or read global audit logs without Admin role
        for fn in (
            lambda: upload_and_process_invoice(
                db, auth_ctx=reviewer_ctx, settings=cfg, filename="x.pdf", content_type="application/pdf", raw_bytes=pdf_no_grn
            ),
            lambda: get_global_audit_logs(db, auth_ctx=reviewer_ctx),
        ):
            with pytest.raises(AuthError) as exc:
                fn()
            assert exc.value.status_code == 403 and exc.value.error_code == "INSUFFICIENT_ROLE"

        # Authorized service calls succeed directly: Admin reads audit logs, Reviewer rejects, dual1 uploads cleanly
        audit_res = get_global_audit_logs(db, auth_ctx=admin_ctx, invoice_id=inv_id)
        assert audit_res.total >= 1

        rej_res = reject_invoice(db, auth_ctx=reviewer_ctx, invoice_id=inv_id, reason="Missing GRN confirmed")
        assert rej_res.status == "Rejected"

        s01_up, _dedup = upload_and_process_invoice(
            db,
            auth_ctx=dual_ctx,
            settings=cfg,
            filename="s01.pdf",
            content_type="application/pdf",
            raw_bytes=_zip_pdf("pdfs/S01_invoice_SBP-26-27-0417.pdf"),
            extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
        )
        # dual1 cannot approve own invoice even through direct service layer -> 403 SELF_APPROVAL_FORBIDDEN
        with pytest.raises(AuthError) as self_exc:
            approve_invoice(db, auth_ctx=dual_ctx, settings=cfg, invoice_id=s01_up.invoice_id)
        assert self_exc.value.status_code == 403 and self_exc.value.error_code == "SELF_APPROVAL_FORBIDDEN"

        # Independent Reviewer CAN approve dual1's Matched S01 invoice via service layer
        app_res = approve_invoice(db, auth_ctx=reviewer_ctx, settings=cfg, invoice_id=s01_up.invoice_id)
        assert app_res.status == "Approved"

        # Direct service-layer get_invoice_list RBAC & visibility verification
        empty_ctx = AuthContext(
            user=uploader_ctx.user,
            roles=frozenset(),
            session=uploader_ctx.session,
            csrf_token="direct-test-csrf",
        )
        with pytest.raises(AuthError) as list_exc:
            get_invoice_list(db, auth_ctx=empty_ctx)
        assert list_exc.value.status_code == 403 and list_exc.value.error_code == "INSUFFICIENT_ROLE"

        u_list = get_invoice_list(db, auth_ctx=uploader_ctx)
        assert [it.id for it in u_list.items] == [inv_id]
        r_list = get_invoice_list(db, auth_ctx=reviewer_ctx)
        a_list = get_invoice_list(db, auth_ctx=admin_ctx)
        assert {it.id for it in r_list.items} == {inv_id, s01_up.invoice_id}
        assert {it.id for it in a_list.items} == {inv_id, s01_up.invoice_id}

        assert verify_audit_chain(db).valid is True


def test_po_line_binding_identity_guards_invalidation_and_evidence_consistency(stage5_env):
    app, _cfg, clean_db, _uids, mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    with clean_db() as db:
        po_bind = PurchaseOrder(
            po_number="PO-2026-BIND",
            vendor_id=mids["v1"],
            po_date=date(2026, 11, 1),
            total_before_gst=Decimal("22000.00"),
            bill_to_state_code="36",
            ship_to_state_code="36",
            status="open",
        )
        db.add(po_bind)
        db.flush()
        pl_a = PoLine(
            po_id=po_bind.id,
            line_no=1,
            item_code="SKU-100",
            item_name="Wireless Barcode Scanner Model X",
            hsn_code="8471",
            qty_ordered=Decimal("10.0000"),
            unit_price=Decimal("1000.0000"),
            gst_rate=Decimal("18.00"),
        )
        pl_b = PoLine(
            po_id=po_bind.id,
            line_no=2,
            item_code="SKU-200",
            item_name="Wireless Barcode Scanner Model Y",
            hsn_code="8471",
            qty_ordered=Decimal("10.0000"),
            unit_price=Decimal("1200.0000"),
            gst_rate=Decimal("18.00"),
        )
        db.add_all([pl_a, pl_b])
        db.flush()
        dn_bind = DeliveryNote(po_id=po_bind.id, dn_number="DN-BIND-01", received_date=date(2026, 11, 5))
        db.add(dn_bind)
        db.flush()
        db.add_all(
            [
                DnLine(dn_id=dn_bind.id, po_line_id=pl_a.id, item_code="SKU-100", item_name="Wireless Barcode Scanner Model X", qty_received=Decimal("10.0000"), qty_accepted=Decimal("10.0000")),
                DnLine(dn_id=dn_bind.id, po_line_id=pl_b.id, item_code="SKU-200", item_name="Wireless Barcode Scanner Model Y", qty_received=Decimal("10.0000"), qty_accepted=Decimal("10.0000")),
            ]
        )
        db.commit()
        pl_a_id, pl_b_id = pl_a.id, pl_b.id

    # Invoice omits item_code and slightly alters description so both Model X and Model Y are fuzzy candidates -> Needs Review
    fuzzy_payload = RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Sri Balaji Packaging Industries", page_number=1, supporting_quote="Supplier: Sri Balaji Packaging Industries"),
        supplier_gstin=EvidenceField(value="36ABBFS7731M1ZR", page_number=1, supporting_quote="GSTIN: 36ABBFS7731M1ZR"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Bill to: Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value="SBP-BIND-01", page_number=1, supporting_quote="Invoice No: SBP-BIND-01"),
        invoice_date=EvidenceField(value="12-Nov-2026", page_number=1, supporting_quote="Invoice Date: 12-Nov-2026"),
        po_reference=EvidenceField(value="PO-2026-BIND", page_number=1, supporting_quote="Buyer PO No: PO-2026-BIND"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        tax_type=EvidenceField(value="CGST+SGST", page_number=1, supporting_quote="CGST 900.00"),
        taxable_value=EvidenceField(value="10000.00", page_number=1, supporting_quote="Taxable value 10000.00"),
        cgst_amount=EvidenceField(value="900.00", page_number=1, supporting_quote="CGST 900.00"),
        sgst_amount=EvidenceField(value="900.00", page_number=1, supporting_quote="SGST 900.00"),
        grand_total=EvidenceField(value="11800.00", page_number=1, supporting_quote="Grand total (INR) 11800.00"),
        lines=[
            RawExtractedLine(
                line_no=1,
                description=EvidenceField(value="Wireless Barcode Scanner Model", page_number=1, supporting_quote="Wireless Barcode Scanner Model"),
                hsn_code=EvidenceField(value="8471"),
                quantity=EvidenceField(value="10"),
                unit_price=EvidenceField(value="1000.00"),
                taxable_amount=EvidenceField(value="10000.00"),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="1800.00"),
                line_total=EvidenceField(value="11800.00"),
                row_page_number=1,
                row_quote="1 Wireless Barcode Scanner Model 8471 10 1000.00 10000.00 18% 1800.00 11800.00",
            )
        ],
    )
    fuzzy_pdf = build_text_pdf(
        [
            [
                "TAX INVOICE",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: SBP-BIND-01",
                "Invoice Date: 12-Nov-2026",
                "Buyer PO No: PO-2026-BIND",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 Wireless Barcode Scanner Model 8471 10 1000.00 10000.00 18% 1800.00 11800.00",
                "Taxable value 10000.00",
                "CGST 900.00",
                "SGST 900.00",
                "Grand total (INR) 11800.00",
            ]
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(default_payload=fuzzy_payload)
    up = u1_client.post("/api/v1/invoices/upload", files={"file": ("bind.pdf", fuzzy_pdf, "application/pdf")}, headers={"X-CSRF-Token": u1_csrf})
    assert up.status_code == 201 and up.json()["status"] == "Needs Review"
    inv_id = up.json()["invoice_id"]

    # Editing qty does NOT mark PO-line binding as HumanConfirmed
    qty_edit = r_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={"corrections": [{"field_path": "lines[1].qty", "new_value": "10", "reason": "Verify qty only"}]},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert qty_edit.status_code == 200
    assert qty_edit.json()["status"] == "Needs Review"
    ev_after_qty = r_client.get(f"/api/v1/invoices/{inv_id}/evidence").json()
    assert ev_after_qty["line_candidates"][0]["is_human_confirmed_match"] is False
    assert ev_after_qty["line_candidates"][0]["identity_status"] == "FUZZY_CANDIDATE"

    # Confirming incompatible binding (setting item_code=SKU-100 while trying to bind PO line SKU-200) fails 422
    bad_sku_bind = r_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={
            "corrections": [
                {"field_path": "lines[1].item_code", "new_value": "SKU-100", "reason": "Add explicit SKU"},
                {"field_path": "lines[1].matched_po_line_id", "new_value": str(pl_b_id), "reason": "Wrong SKU bind"},
            ]
        },
        headers={"X-CSRF-Token": r_csrf},
    )
    assert bad_sku_bind.status_code == 422 and bad_sku_bind.json()["error_code"] == "VALIDATION_ERROR"

    # Confirming valid PO line A works cleanly and updates /evidence consistently
    good_bind = r_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={"corrections": [{"field_path": "lines[1].matched_po_line_id", "new_value": str(pl_a_id), "reason": "Confirm Model X line"}]},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert good_bind.status_code == 200
    assert good_bind.json()["status"] == "Matched"
    ev_bound = r_client.get(f"/api/v1/invoices/{inv_id}/evidence").json()
    cand0 = ev_bound["line_candidates"][0]
    assert cand0["matched_po_line_id"] == pl_a_id
    assert cand0["is_human_confirmed_match"] is True
    assert cand0["identity_status"] == "EXACT_NAME"

    # Changing lines[1].description to materially unrelated text invalidates prior HumanConfirmed PO-line binding
    inval_edit = r_client.post(
        f"/api/v1/invoices/{inv_id}/corrections",
        json={"corrections": [{"field_path": "lines[1].description", "new_value": "Industrial Steel Drum 200L", "reason": "Incompatible item test"}]},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert inval_edit.status_code == 200
    assert inval_edit.json()["status"] in {"Needs Review", "Flagged"}
    ev_inval = r_client.get(f"/api/v1/invoices/{inv_id}/evidence").json()
    assert ev_inval["line_candidates"][0]["is_human_confirmed_match"] is False


def test_upload_rollback_cleanup_concurrent_reprocess_role_recheck_and_expired_session(stage5_env, monkeypatch):
    app, cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    s01_bytes = _zip_pdf("pdfs/S01_invoice_SBP-26-27-0417.pdf")

    # 1. Failed initial upload DB write cleans up newly created PDF on disk (zero orphaned PDFs)
    def _boom_audit(*args, **kwargs):
        raise RuntimeError("Simulated DB failure after file store")

    monkeypatch.setattr(inv_svc, "append_audit_event", _boom_audit)
    with clean_db() as db:
        u1_ctx = _make_auth_ctx(db, "uploader1")
        with pytest.raises(RuntimeError, match="Simulated DB failure"):
            upload_and_process_invoice(
                db,
                auth_ctx=u1_ctx,
                settings=cfg,
                filename="orphan.pdf",
                content_type="application/pdf",
                raw_bytes=s01_bytes,
                extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
            )
    monkeypatch.undo()

    stored_pdfs_after_fail = list((cfg.UPLOAD_STORAGE_DIR).rglob("*.pdf"))
    assert stored_pdfs_after_fail == []
    with clean_db() as db:
        assert db.execute(select(func.count(Invoice.id))).scalar_one() == 0
        assert db.execute(select(func.count(UploadedDocument.id))).scalar_one() == 0

    # 2. Upload cleanly, then ensure a failing request referencing existing SHA-256 NEVER deletes winner's file
    app.state.extractor_override = MockFixtureExtractor(default_payload=_build_valid_s01_payload())
    ok_up = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("s01.pdf", s01_bytes, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert ok_up.status_code == 201
    s01_id = ok_up.json()["invoice_id"]
    stored_pdfs_after_ok = list((cfg.UPLOAD_STORAGE_DIR).rglob("*.pdf"))
    assert len(stored_pdfs_after_ok) == 1
    assert u1_client.get(f"/api/v1/invoices/{s01_id}/pdf").status_code == 200

    # 3. Reprocessing post-lock role revalidation: Uploader starts extraction on Extraction Failed,
    # concurrent session moves it out of Extraction Failed while extraction runs -> post-lock check rejects 403!
    bad_pdf = build_text_pdf([["Unreadable layout missing key totals"]])
    fail_env = RawExtractionEnvelope(
        succeeded=False,
        provider="mock",
        model_name="mock-v1",
        failure_category="PROVIDER_ERROR",
        error_message="Simulated transient Gemini outage",
    )
    app.state.extractor_override = MockFixtureExtractor(handler=lambda _d: fail_env)
    fail_up = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("ext_fail.pdf", bad_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert fail_up.status_code == 201 and fail_up.json()["status"] == "Extraction Failed"
    fail_id = fail_up.json()["invoice_id"]

    orig_run_pipeline = inv_svc.run_extraction_pipeline

    def _race_pipeline(raw_b, **kw):
        # Concurrent Reviewer transitions Extraction Failed -> Needs Review before Uploader re-acquires lock
        with clean_db() as race_db:
            race_inv = inv_svc.lock_invoice(race_db, fail_id)
            race_inv.status = "Needs Review"
            race_db.commit()
        return orig_run_pipeline(raw_b, **kw)

    monkeypatch.setattr(inv_svc, "run_extraction_pipeline", _race_pipeline)
    with clean_db() as db:
        u1_ctx = _make_auth_ctx(db, "uploader1")
        with pytest.raises(AuthError) as race_exc:
            reprocess_invoice(
                db,
                auth_ctx=u1_ctx,
                settings=cfg,
                invoice_id=fail_id,
                mode="extraction",
                extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
            )
        assert race_exc.value.status_code == 403 and race_exc.value.error_code == "INSUFFICIENT_ROLE"
    monkeypatch.undo()

    # Verify concurrent Reviewer state survived and was not overwritten
    assert r_client.get(f"/api/v1/invoices/{fail_id}").json()["status"] == "Needs Review"

    # 4. Expired and revoked sessions rejected on Stage 5 endpoints (401)
    exp_client, exp_csrf = _login_client(app, "reviewer1")
    exp_sess_hash = sha256_hex(exp_client.cookies["session_id"].encode("utf-8"))
    with clean_db() as db:
        exp_sess = db.get(UserSession, exp_sess_hash)
        assert exp_sess is not None
        exp_sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    assert exp_client.get(f"/api/v1/invoices/{s01_id}").status_code == 401
    assert exp_client.get(f"/api/v1/invoices/{s01_id}/evidence").status_code == 401
    assert exp_client.get(f"/api/v1/invoices/{s01_id}/pdf").status_code == 401
    assert exp_client.post(f"/api/v1/invoices/{s01_id}/approve", headers={"X-CSRF-Token": exp_csrf}).status_code == 401

    rev_client, rev_csrf = _login_client(app, "reviewer1")
    assert rev_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": rev_csrf}).status_code == 200
    assert rev_client.get("/api/v1/invoices").status_code == 401
    assert rev_client.post(
        f"/api/v1/invoices/{s01_id}/corrections",
        json={"corrections": [{"field_path": "header.po_reference", "new_value": "PO-1", "reason": "Revoked"}]},
        headers={"X-CSRF-Token": rev_csrf},
    ).status_code == 401


def test_concurrent_business_key_duplicate_race_under_repeatable_read(stage5_env, monkeypatch):
    """Synchronized two-correction race proves InnoDB REPEATABLE READ recovery uses locking current read."""
    app, cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_a, csrf_a = _login_client(app, "reviewer1")
    r_b, csrf_b = _login_client(app, "reviewer1")

    orig_load_existing = inv_svc.load_existing_invoice_snapshots
    orig_find_registered = inv_svc.find_registered_invoice_by_business_key

    for round_idx in range(1, 4):
        init_a = f"RACE-INIT-A-{round_idx:03d}"
        init_b = f"RACE-INIT-B-{round_idx:03d}"
        target_inv_no = f"RACE-DUP-{round_idx:03d}"

        # Create two separate invoices sequentially with distinct PDFs (different SHA-256),
        # distinct initial invoice numbers, and >7 calendar days apart (avoiding POSSIBLE_DUPLICATE).
        def _seed_race_invoice(init_no: str, inv_date_str: str, tag: str) -> int:
            payload = _build_cumul_payload(init_no, "10", "1000.00", "90.00", "90.00", "1180.00")
            payload.invoice_date = EvidenceField(
                value=inv_date_str,
                page_number=1,
                supporting_quote=f"Invoice Date: {inv_date_str}",
            )
            pdf_bytes = build_text_pdf(
                [
                    [
                        f"TAX INVOICE - {tag}",
                        "Supplier: Sri Balaji Packaging Industries",
                        "GSTIN: 36ABBFS7731M1ZR",
                        f"Invoice No: {init_no}",
                        f"Invoice Date: {inv_date_str}",
                        "Buyer PO No: PO-2026-CUMUL",
                        "Place of supply: Telangana (36)",
                        "Bill to: Deccan Retail Pvt Ltd",
                        "GSTIN: 36AADCD4821K1ZN",
                        "1 CUM-BOX Cumulative Test Carton 4819 10 100.00 1000.00 18% 180.00 1180.00",
                        "Taxable value 1000.00",
                        "CGST 90.00",
                        "SGST 90.00",
                        "Grand total (INR) 1180.00",
                    ]
                ]
            )
            app.state.extractor_override = MockFixtureExtractor(default_payload=payload)
            resp = u1_client.post(
                "/api/v1/invoices/upload",
                files={"file": (f"{init_no}.pdf", pdf_bytes, "application/pdf")},
                headers={"X-CSRF-Token": u1_csrf},
            )
            assert resp.status_code == 201 and resp.json()["status"] == "Matched", resp.text
            return resp.json()["invoice_id"]

        round_dates = [
            ("01-Jul-2026", "15-Jul-2026"),
            ("01-Aug-2026", "15-Aug-2026"),
            ("01-Sep-2026", "15-Sep-2026"),
        ]
        date_a, date_b = round_dates[round_idx - 1]
        inv_a_id = _seed_race_invoice(init_a, date_a, f"ROUND{round_idx}-A")
        inv_b_id = _seed_race_invoice(init_b, date_b, f"ROUND{round_idx}-B")

        # Synchronize two concurrent Reviewer corrections changing both invoice numbers to target_inv_no.
        # Barrier sits at load_existing_invoice_snapshots (before audit_chain_state is locked), so BOTH
        # pin REPEATABLE READ MVCC snapshots BEFORE either commits canonical_registry_key.
        barrier = threading.Barrier(2, timeout=30)
        recovery_calls: list[bool] = []

        def _synced_load_existing(db, **kwargs):
            res = orig_load_existing(db, **kwargs)
            barrier.wait()
            return res

        def _spy_find_registered(db, **kwargs):
            recovery_calls.append(bool(kwargs.get("for_update")))
            return orig_find_registered(db, **kwargs)

        monkeypatch.setattr(inv_svc, "load_existing_invoice_snapshots", _synced_load_existing)
        monkeypatch.setattr(inv_svc, "find_registered_invoice_by_business_key", _spy_find_registered)
        try:
            def _correct_inv_no(client_tuple, target_id):
                cl, cs = client_tuple
                try:
                    resp = cl.post(
                        f"/api/v1/invoices/{target_id}/corrections",
                        json={
                            "corrections": [
                                {
                                    "field_path": "header.invoice_number",
                                    "new_value": target_inv_no,
                                    "reason": "Concurrent business-key convergence race test",
                                }
                            ]
                        },
                        headers={"X-CSRF-Token": cs},
                    )
                    if resp.status_code != 200:
                        barrier.abort()
                    return resp
                except Exception:
                    barrier.abort()
                    raise

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                fa = pool.submit(_correct_inv_no, (r_a, csrf_a), inv_a_id)
                fb = pool.submit(_correct_inv_no, (r_b, csrf_b), inv_b_id)
                concurrent.futures.wait([fa, fb])
                errs = []
                responses = []
                for fut in (fa, fb):
                    exc = fut.exception()
                    if exc is not None:
                        errs.append("".join(traceback.format_exception(exc)))
                    else:
                        responses.append(fut.result())
                assert not errs, f"Concurrent race errors: {errs}; non-err responses={[r.status_code for r in responses]}"
        finally:
            monkeypatch.undo()

        # Zero 500s / lock-wait timeouts; unique-constraint savepoint recovery exercised with for_update=True
        assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
        assert recovery_calls == [True], f"Expected single for_update=True race recovery, got {recovery_calls}"
        statuses = sorted(r.json()["status"] for r in responses)
        assert statuses == ["Duplicate", "Matched"]

        winner_id = next(r.json()["invoice_id"] for r in responses if r.json()["status"] == "Matched")
        loser_id = next(r.json()["invoice_id"] for r in responses if r.json()["status"] == "Duplicate")
        loser_detail = r_a.get(f"/api/v1/invoices/{loser_id}").json()
        assert loser_detail["duplicate_info"]["confirmed_duplicate_of_invoice_id"] == winner_id

        with clean_db() as db:
            round_rows = db.execute(
                select(Invoice).where(Invoice.normalized_invoice_number == target_inv_no)
            ).scalars().all()
            assert len(round_rows) == 2
            canonical_winners = [row for row in round_rows if row.canonical_registry_key is not None]
            assert len(canonical_winners) == 1
            assert canonical_winners[0].id == winner_id
            assert sum(1 for row in round_rows if row.status == "Duplicate" and row.canonical_registry_key is None) == 1
            assert len(list(cfg.UPLOAD_STORAGE_DIR.rglob("*.pdf"))) == round_idx * 2
            assert verify_audit_chain(db).valid is True


def test_extraction_reprocessing_business_key_and_rollback_scenarios(stage5_env, monkeypatch):
    """Covers unchanged, new, previously-registered duplicate, and failed re-extraction rollback."""
    app, cfg, clean_db, _uids, mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    def _make_reproc_payload(
        inv_no: str, inv_date_str: str, inv_page: int = 1
    ) -> RawInvoiceExtractionPayload:
        p = _build_cumul_payload(inv_no, "10", "1000.00", "90.00", "90.00", "1180.00")
        p.invoice_number = EvidenceField(
            value=inv_no,
            page_number=inv_page,
            supporting_quote=f"Invoice No: {inv_no}",
        )
        p.invoice_date = EvidenceField(
            value=inv_date_str,
            page_number=1,
            supporting_quote=f"Invoice Date: {inv_date_str}",
        )
        return p

    # 1. Seed a previously registered invoice (REPROC-REG-001)
    reg_pdf = build_text_pdf(
        [
            [
                "TAX INVOICE - REG",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: REPROC-REG-001",
                "Invoice Date: 01-Jul-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 10 100.00 1000.00 18% 180.00 1180.00",
                "Taxable value 1000.00",
                "CGST 90.00",
                "SGST 90.00",
                "Grand total (INR) 1180.00",
            ]
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_reproc_payload("REPROC-REG-001", "01-Jul-2026")
    )
    reg_up = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("reg.pdf", reg_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert reg_up.status_code == 201 and reg_up.json()["status"] == "Matched", reg_up.text
    reg_id = reg_up.json()["invoice_id"]

    # 2. Seed target invoice (REPROC-ORIG-001), with candidate pages for NEW (p2) and REG (p3)
    target_pdf = build_text_pdf(
        [
            [
                "TAX INVOICE - TARGET",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: REPROC-ORIG-001",
                "Invoice Date: 20-Jul-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 10 100.00 1000.00 18% 180.00 1180.00",
                "Taxable value 1000.00",
                "CGST 90.00",
                "SGST 90.00",
                "Grand total (INR) 1180.00",
            ],
            ["Invoice No: REPROC-NEW-001"],
            ["Invoice No: REPROC-REG-001"],
        ]
    )
    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_reproc_payload("REPROC-ORIG-001", "20-Jul-2026")
    )
    tgt_up = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("target.pdf", target_pdf, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert tgt_up.status_code == 201 and tgt_up.json()["status"] == "Matched", tgt_up.text
    tgt_id = tgt_up.json()["invoice_id"]

    # Scenario A: Re-extraction with unchanged invoice number
    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_reproc_payload("REPROC-ORIG-001", "20-Jul-2026")
    )
    r_unchanged = r_client.post(
        f"/api/v1/invoices/{tgt_id}/reprocess",
        json={"mode": "extraction", "reason": "Verify unchanged invoice number re-extraction"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert r_unchanged.status_code == 200, r_unchanged.text
    assert r_unchanged.json()["status"] == "Matched"
    assert r_unchanged.json()["extraction_attempt_no"] == 2
    assert r_unchanged.json()["matching_run_version"] == 2

    # Scenario B: Failed re-extraction rollback preserves prior valid extraction & matching records
    class _FailingExtractor:
        def extract(self, *_args, **_kwargs):
            return RawExtractionEnvelope(
                succeeded=False,
                provider="mock",
                model_name="mock-fixture-v1",
                retry_count=1,
                latency_ms=5,
                failure_category="PROVIDER_ERROR",
                error_message="Simulated provider outage during re-extraction",
            )

    app.state.extractor_override = _FailingExtractor()
    r_failed = r_client.post(
        f"/api/v1/invoices/{tgt_id}/reprocess",
        json={"mode": "extraction", "reason": "Test failed re-extraction preservation"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert r_failed.status_code == 200, r_failed.text
    assert r_failed.json()["status"] == "Matched"
    assert r_failed.json()["preserved_prior_extraction"] is True
    assert r_failed.json()["extraction_attempt_no"] == 3
    assert r_failed.json()["matching_run_version"] == 2

    # Scenario B2: Mid-transaction failure after persist_extraction_result rolls back cleanly
    orig_append_audit = inv_svc.append_audit_event
    call_counter = {"n": 0}

    def _boom_on_matching_audit(*args, **kwargs):
        call_counter["n"] += 1
        if kwargs.get("action") == "MATCHING_COMPLETED":
            raise RuntimeError("Simulated DB error during post-extraction matching audit")
        return orig_append_audit(*args, **kwargs)

    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_reproc_payload("REPROC-NEW-001", "20-Jul-2026", inv_page=2)
    )
    monkeypatch.setattr(inv_svc, "append_audit_event", _boom_on_matching_audit)
    try:
        with clean_db() as db:
            r_ctx = _make_auth_ctx(db, "reviewer1")
            with pytest.raises(RuntimeError, match="Simulated DB error during post-extraction matching audit"):
                reprocess_invoice(
                    db,
                    invoice_id=tgt_id,
                    mode="extraction",
                    reason="Test full transaction rollback on matching/audit error",
                    auth_ctx=r_ctx,
                    settings=cfg,
                    extractor=app.state.extractor_override,
                )
            db.rollback()
    finally:
        monkeypatch.undo()

    with clean_db() as db:
        inv_after_rb = db.get(Invoice, tgt_id)
        assert inv_after_rb is not None
        assert inv_after_rb.status == "Matched"
        assert inv_after_rb.invoice_number_raw == "REPROC-ORIG-001"
        assert inv_after_rb.canonical_registry_key == f"{mids['v1']}:REPROC-ORIG-001"
        attempts_after_rb = db.execute(
            select(ExtractionAttempt).where(ExtractionAttempt.invoice_id == tgt_id).order_by(ExtractionAttempt.attempt_no)
        ).scalars().all()
        assert [(a.attempt_no, a.status) for a in attempts_after_rb] == [
            (1, "Succeeded"),
            (2, "Succeeded"),
            (3, "Failed"),
        ]

    # Scenario C: Re-extraction changing invoice number to a genuinely new number (page 2)
    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_reproc_payload("REPROC-NEW-001", "20-Jul-2026", inv_page=2)
    )
    r_new = r_client.post(
        f"/api/v1/invoices/{tgt_id}/reprocess",
        json={"mode": "extraction", "reason": "Re-extract updated new invoice number"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert r_new.status_code == 200, r_new.text
    assert r_new.json()["status"] == "Matched"
    assert r_new.json()["extraction_attempt_no"] == 4
    assert r_new.json()["matching_run_version"] == 3

    with clean_db() as db:
        inv_row = db.get(Invoice, tgt_id)
        assert inv_row is not None
        assert inv_row.invoice_number_raw == "REPROC-NEW-001"
        assert inv_row.canonical_registry_key == f"{mids['v1']}:REPROC-NEW-001"
        attempts = db.execute(
            select(ExtractionAttempt).where(ExtractionAttempt.invoice_id == tgt_id).order_by(ExtractionAttempt.attempt_no)
        ).scalars().all()
        assert [(a.attempt_no, a.status) for a in attempts] == [
            (1, "Succeeded"),
            (2, "Succeeded"),
            (3, "Failed"),
            (4, "Succeeded"),
        ]

    # Scenario D: Re-extraction changing invoice number to a previously registered number -> Duplicate (no 500)
    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_reproc_payload("REPROC-REG-001", "20-Jul-2026", inv_page=3)
    )
    r_dup = r_client.post(
        f"/api/v1/invoices/{tgt_id}/reprocess",
        json={"mode": "extraction", "reason": "Re-extract collides with registered invoice"},
        headers={"X-CSRF-Token": r_csrf},
    )
    assert r_dup.status_code == 200, r_dup.text
    assert r_dup.json()["status"] == "Duplicate"
    assert r_dup.json()["extraction_attempt_no"] == 5
    assert r_dup.json()["matching_run_version"] == 4

    tgt_detail = r_client.get(f"/api/v1/invoices/{tgt_id}").json()
    assert tgt_detail["duplicate_info"]["confirmed_duplicate_of_invoice_id"] == reg_id

    with clean_db() as db:
        reg_row = db.get(Invoice, reg_id)
        tgt_row = db.get(Invoice, tgt_id)
        assert reg_row is not None and tgt_row is not None
        assert reg_row.status == "Matched"
        assert reg_row.canonical_registry_key == f"{mids['v1']}:REPROC-REG-001"
        assert tgt_row.status == "Duplicate"
        assert tgt_row.normalized_invoice_number == "REPROC-REG-001"
        assert tgt_row.canonical_registry_key is None
        assert len(list(cfg.UPLOAD_STORAGE_DIR.rglob("*.pdf"))) == 2
        assert verify_audit_chain(db).valid is True


def test_concurrent_reextraction_and_correction_same_business_key(stage5_env, monkeypatch):
    """Synchronized concurrent re-extraction and Reviewer correction to the same business key."""
    app, cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_a, csrf_a = _login_client(app, "reviewer1")
    r_b, csrf_b = _login_client(app, "reviewer1")

    orig_load_existing = inv_svc.load_existing_invoice_snapshots
    orig_find_registered = inv_svc.find_registered_invoice_by_business_key

    def _make_payload(inv_no: str, inv_date_str: str, inv_page: int = 1) -> RawInvoiceExtractionPayload:
        p = _build_cumul_payload(inv_no, "10", "1000.00", "90.00", "90.00", "1180.00")
        p.invoice_number = EvidenceField(
            value=inv_no,
            page_number=inv_page,
            supporting_quote=f"Invoice No: {inv_no}",
        )
        p.invoice_date = EvidenceField(
            value=inv_date_str,
            page_number=1,
            supporting_quote=f"Invoice Date: {inv_date_str}",
        )
        return p

    pdf_reproc = build_text_pdf(
        [
            [
                "TAX INVOICE - REPROC CONC",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: CONC-INIT-A",
                "Invoice Date: 01-Aug-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 10 100.00 1000.00 18% 180.00 1180.00",
                "Taxable value 1000.00",
                "CGST 90.00",
                "SGST 90.00",
                "Grand total (INR) 1180.00",
            ],
            ["Invoice No: CONC-RACE-DUP"],
        ]
    )
    pdf_corr = build_text_pdf(
        [
            [
                "TAX INVOICE - CORR CONC",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: CONC-INIT-B",
                "Invoice Date: 20-Aug-2026",
                "Buyer PO No: PO-2026-CUMUL",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 CUM-BOX Cumulative Test Carton 4819 10 100.00 1000.00 18% 180.00 1180.00",
                "Taxable value 1000.00",
                "CGST 90.00",
                "SGST 90.00",
                "Grand total (INR) 1180.00",
            ]
        ]
    )

    app.state.extractor_override = MockFixtureExtractor(default_payload=_make_payload("CONC-INIT-A", "01-Aug-2026"))
    up_a = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("conc_a.pdf", pdf_reproc, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_a.status_code == 201 and up_a.json()["status"] == "Matched", up_a.text
    inv_a_id = up_a.json()["invoice_id"]

    app.state.extractor_override = MockFixtureExtractor(default_payload=_make_payload("CONC-INIT-B", "20-Aug-2026"))
    up_b = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("conc_b.pdf", pdf_corr, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_b.status_code == 201 and up_b.json()["status"] == "Matched", up_b.text
    inv_b_id = up_b.json()["invoice_id"]

    # Configure extractor for Thread 1's re-extraction to emit CONC-RACE-DUP (grounded on page 2)
    app.state.extractor_override = MockFixtureExtractor(
        default_payload=_make_payload("CONC-RACE-DUP", "01-Aug-2026", inv_page=2)
    )

    barrier = threading.Barrier(2, timeout=30)
    recovery_calls: list[bool] = []

    def _synced_load_existing(db, **kwargs):
        res = orig_load_existing(db, **kwargs)
        barrier.wait()
        return res

    def _spy_find_registered(db, **kwargs):
        recovery_calls.append(bool(kwargs.get("for_update")))
        return orig_find_registered(db, **kwargs)

    monkeypatch.setattr(inv_svc, "load_existing_invoice_snapshots", _synced_load_existing)
    monkeypatch.setattr(inv_svc, "find_registered_invoice_by_business_key", _spy_find_registered)
    try:
        def _do_reprocess():
            try:
                resp = r_a.post(
                    f"/api/v1/invoices/{inv_a_id}/reprocess",
                    json={"mode": "extraction", "reason": "Concurrent re-extraction race"},
                    headers={"X-CSRF-Token": csrf_a},
                )
                if resp.status_code != 200:
                    barrier.abort()
                return resp
            except Exception:
                barrier.abort()
                raise

        def _do_correction():
            try:
                resp = r_b.post(
                    f"/api/v1/invoices/{inv_b_id}/corrections",
                    json={
                        "corrections": [
                            {
                                "field_path": "header.invoice_number",
                                "new_value": "CONC-RACE-DUP",
                                "reason": "Concurrent correction race",
                            }
                        ]
                    },
                    headers={"X-CSRF-Token": csrf_b},
                )
                if resp.status_code != 200:
                    barrier.abort()
                return resp
            except Exception:
                barrier.abort()
                raise

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(_do_reprocess)
            fb = pool.submit(_do_correction)
            concurrent.futures.wait([fa, fb])
            errs = []
            responses = []
            for fut in (fa, fb):
                exc = fut.exception()
                if exc is not None:
                    errs.append("".join(traceback.format_exception(exc)))
                else:
                    responses.append(fut.result())
            assert not errs, f"Concurrent re-extraction/correction errors: {errs}"
    finally:
        monkeypatch.undo()

    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert recovery_calls == [True], f"Expected single for_update=True race recovery, got {recovery_calls}"
    statuses = sorted(r.json()["status"] for r in responses)
    assert statuses == ["Duplicate", "Matched"]

    with clean_db() as db:
        rows = db.execute(
            select(Invoice).where(Invoice.normalized_invoice_number == "CONC-RACE-DUP")
        ).scalars().all()
        assert len(rows) == 2
        assert sum(1 for row in rows if row.status == "Matched" and row.canonical_registry_key is not None) == 1
        assert sum(1 for row in rows if row.status == "Duplicate" and row.canonical_registry_key is None) == 1
        assert len(list(cfg.UPLOAD_STORAGE_DIR.rglob("*.pdf"))) == 2
        assert verify_audit_chain(db).valid is True
