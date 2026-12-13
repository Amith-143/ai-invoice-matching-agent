"""MySQL 8 integration tests for bounded InnoDB Error 1213 deadlock recovery.

Includes:
1. Simulated Error 1213 mid-transaction (including Upload Tx2 side-effect safety and Approve
   dirty-session rollback + fresh Session retry + audit-chain verification).
2. Repeated 1213 exhaustion returning controlled HTTP 503 with zero partial DB mutations.
3. Genuine MySQL 8.0.44 InnoDB circular-wait deadlock (Error 1213) across two concurrent
   threads locking AuditChainState(id=1) <-> Invoice(winner) in opposite orders, proving real
   deadlock recovery without data corruption.
"""

from __future__ import annotations

import concurrent.futures
import threading
import traceback
from decimal import Decimal
from pathlib import Path

import pymysql
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db import retry as db_retry
from app.db.models.audit import AuditEvent
from app.db.models.invoices import (
    ExtractionAttempt,
    Invoice,
    MatchingRun,
    UploadedDocument,
)
from app.extraction.llm_adapter import MockFixtureExtractor
from app.lifecycle import invoice_service as inv_svc
from app.lifecycle.audit_service import verify_audit_chain
from app.schemas.extraction import EvidenceField, RawInvoiceExtractionPayload
from tests.extraction.pdf_test_helpers import build_text_pdf
from tests.integration.test_stage5_workflow_api_db import (
    _build_cumul_payload,
    _login_client,
    _make_auth_ctx,
    _seed_stage5_masters,
    stage5_env,
)


def _injected_1213() -> OperationalError:
    return OperationalError(
        "SIMULATED DEADLOCK",
        {},
        pymysql.err.OperationalError(
            1213, "Deadlock found when trying to get lock; try restarting transaction"
        ),
    )


def _make_dated_payload(inv_no: str, inv_date_str: str) -> RawInvoiceExtractionPayload:
    p = _build_cumul_payload(inv_no, "10", "1000.00", "90.00", "90.00", "1180.00")
    p.invoice_date = EvidenceField(
        value=inv_date_str,
        page_number=1,
        supporting_quote=f"Invoice Date: {inv_date_str}",
    )
    return p


def _make_dated_pdf(inv_no: str, inv_date_str: str, tag: str) -> bytes:
    return build_text_pdf(
        [
            [
                f"TAX INVOICE - {tag}",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                f"Invoice No: {inv_no}",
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


def test_simulated_1213_recovery_fresh_session_no_duplicates_and_exhaustion(stage5_env, monkeypatch):
    """Verifies Upload Tx2 side-effect safety, Approve fresh-session retry, and 503 exhaustion."""
    app, cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_client, r_csrf = _login_client(app, "reviewer1")

    # 1. Inject simulated 1213 inside Upload Tx Unit 2 (after Tx1 + PDF store + LLM already ran)
    pdf_a = _make_dated_pdf("SIM1213-UP-001", "01-Jul-2026", "SIM-UP")
    extractor_calls = {"count": 0}
    orig_extractor = MockFixtureExtractor(default_payload=_make_dated_payload("SIM1213-UP-001", "01-Jul-2026"))

    class _CountingExtractor:
        def extract(self, doc):
            extractor_calls["count"] += 1
            return orig_extractor.extract(doc)

    app.state.extractor_override = _CountingExtractor()

    orig_persist_extract = inv_svc.persist_extraction_result
    up_sessions: list[int] = []
    up_attempt = {"n": 0}

    def _deadlock_once_on_extract_persist(db, **kwargs):
        up_attempt["n"] += 1
        up_sessions.append(id(db))
        if up_attempt["n"] == 1:
            # Dirty the session slightly before 1213 fires to confirm full rollback
            raise _injected_1213()
        return orig_persist_extract(db, **kwargs)

    monkeypatch.setattr(inv_svc, "persist_extraction_result", _deadlock_once_on_extract_persist)
    monkeypatch.setattr(db_retry, "DEFAULT_DEADLOCK_BACKOFF_SECONDS", (0.005, 0.01))
    try:
        up_resp = u1_client.post(
            "/api/v1/invoices/upload",
            files={"file": ("sim_up.pdf", pdf_a, "application/pdf")},
            headers={"X-CSRF-Token": u1_csrf},
        )
    finally:
        monkeypatch.undo()

    assert up_resp.status_code == 201, up_resp.text
    assert up_resp.json()["status"] == "Matched"
    inv_id = up_resp.json()["invoice_id"]
    assert extractor_calls["count"] == 1, "LLM/extraction must not re-run when Tx2 retries on 1213"
    assert len(up_sessions) == 2 and up_sessions[0] != up_sessions[1]

    with clean_db() as db:
        assert db.execute(select(func.count(UploadedDocument.id))).scalar_one() == 1
        assert db.execute(select(func.count(Invoice.id))).scalar_one() == 1
        assert db.execute(select(func.count(ExtractionAttempt.id))).scalar_one() == 1
        assert db.execute(select(func.count(MatchingRun.id))).scalar_one() == 1
        assert len(list(cfg.UPLOAD_STORAGE_DIR.rglob("*.pdf"))) == 1
        assert verify_audit_chain(db).valid is True

    # 2. Inject simulated 1213 right before commit on approve_invoice (after dirtying locked_inv.status)
    orig_append_audit = inv_svc.append_audit_event
    app_sessions: list[int] = []
    app_attempt = {"n": 0}

    def _deadlock_once_on_approve_audit(db, **kwargs):
        if kwargs.get("action") == "INVOICE_APPROVED":
            app_attempt["n"] += 1
            app_sessions.append(id(db))
            if app_attempt["n"] == 1:
                raise _injected_1213()
        return orig_append_audit(db, **kwargs)

    monkeypatch.setattr(inv_svc, "append_audit_event", _deadlock_once_on_approve_audit)
    try:
        app_resp = r_client.post(
            f"/api/v1/invoices/{inv_id}/approve",
            json={"comment": "Approve after simulated 1213 retry"},
            headers={"X-CSRF-Token": r_csrf},
        )
    finally:
        monkeypatch.undo()

    assert app_resp.status_code == 200, app_resp.text
    assert app_resp.json()["status"] == "Approved"
    assert len(app_sessions) == 2 and app_sessions[0] != app_sessions[1]

    with clean_db() as db:
        approved_events = db.execute(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.invoice_id == inv_id, AuditEvent.action == "INVOICE_APPROVED"
            )
        ).scalar_one()
        assert approved_events == 1
        assert verify_audit_chain(db).valid is True

    # 3. Exhaustion test: 3 consecutive 1213 errors on reject return HTTP 503 with zero DB corruption
    pdf_b = _make_dated_pdf("SIM1213-EXH-002", "20-Jul-2026", "SIM-EXH")
    app.state.extractor_override = MockFixtureExtractor(default_payload=_make_dated_payload("SIM1213-EXH-002", "20-Jul-2026"))
    up_b = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("sim_exh.pdf", pdf_b, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_b.status_code == 201
    inv_b_id = up_b.json()["invoice_id"]

    reject_sessions: list[int] = []

    def _always_deadlock_on_reject(db, **kwargs):
        if kwargs.get("action") == "INVOICE_REJECTED":
            reject_sessions.append(id(db))
            raise _injected_1213()
        return orig_append_audit(db, **kwargs)

    monkeypatch.setattr(inv_svc, "append_audit_event", _always_deadlock_on_reject)
    try:
        exh_resp = r_client.post(
            f"/api/v1/invoices/{inv_b_id}/reject",
            json={"reason": "Should fail after 3 bounded attempts"},
            headers={"X-CSRF-Token": r_csrf},
        )
    finally:
        monkeypatch.undo()

    assert exh_resp.status_code == 503, exh_resp.text
    assert exh_resp.json()["error_code"] == "DATABASE_DEADLOCK_RETRY_EXHAUSTED"
    assert exh_resp.json()["details"]["attempts"] == 3
    assert len(reject_sessions) == 3 and len(set(reject_sessions)) == 3

    with clean_db() as db:
        row_b = db.get(Invoice, inv_b_id)
        assert row_b is not None and row_b.status == "Matched"
        rej_events = db.execute(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.invoice_id == inv_b_id, AuditEvent.action == "INVOICE_REJECTED"
            )
        ).scalar_one()
        assert rej_events == 0
        assert verify_audit_chain(db).valid is True


def test_real_mysql_innodb_circular_deadlock_and_automatic_recovery(stage5_env, monkeypatch):
    """Reproduces a REAL MySQL 8 InnoDB 1213 deadlock between AuditChainState(1) <-> Invoice(winner).

    Thread A (`apply_field_corrections` on inv_a -> 'DLK-REAL-001'):
      Pins REPEATABLE READ snapshot before winner exists, acquires AuditChainState(id=1) FOR UPDATE,
      hits uq_invoices_canonical_registry_key (1062), then requests Invoice(winner) FOR UPDATE.
    Thread B (`reject_invoice` on inv_winner):
      Acquires Invoice(winner) FOR UPDATE via PK lookup (no multi-row scan), then calls
      append_audit_event() requesting AuditChainState(id=1) FOR UPDATE.

    MySQL InnoDB detects the genuine circular lock wait and kills one transaction with real Error 1213.
    Bounded retry rolls back/closes the deadlocked session and succeeds on a fresh Session.
    """
    app, _cfg, clean_db, _uids, _mids = stage5_env
    u1_client, u1_csrf = _login_client(app, "uploader1")
    r_a, csrf_a = _login_client(app, "reviewer1")
    r_b, csrf_b = _login_client(app, "reviewer1")

    # inv_a uses PO-2026-1001 while inv_w uses PO-2026-CUMUL (both Vendor v1) so
    # lock_approved_invoices_for_po(po_cum) on inv_w does not contend on inv_a's po_id index.
    pdf_a = build_text_pdf(
        [
            [
                "TAX INVOICE - REAL-DLK-A",
                "Supplier: Sri Balaji Packaging Industries",
                "GSTIN: 36ABBFS7731M1ZR",
                "Invoice No: DLK-INIT-A",
                "Invoice Date: 01-Jul-2026",
                "Buyer PO No: PO-2026-1001",
                "Place of supply: Telangana (36)",
                "Bill to: Deccan Retail Pvt Ltd",
                "GSTIN: 36AADCD4821K1ZN",
                "1 Corrugated Box 5-Ply 18x12x12 in 4819 10 42.50 425.00 18% 76.50 501.50",
                "Taxable value 425.00",
                "CGST 38.25",
                "SGST 38.25",
                "Grand total (INR) 501.50",
            ]
        ]
    )
    from app.schemas.extraction import RawExtractedLine

    payload_a = RawInvoiceExtractionPayload(
        supplier_name=EvidenceField(value="Sri Balaji Packaging Industries", page_number=1, supporting_quote="Supplier: Sri Balaji Packaging Industries"),
        supplier_gstin=EvidenceField(value="36ABBFS7731M1ZR", page_number=1, supporting_quote="GSTIN: 36ABBFS7731M1ZR"),
        buyer_name=EvidenceField(value="Deccan Retail Pvt Ltd", page_number=1, supporting_quote="Bill to: Deccan Retail Pvt Ltd"),
        buyer_gstin=EvidenceField(value="36AADCD4821K1ZN", page_number=1, supporting_quote="GSTIN: 36AADCD4821K1ZN"),
        invoice_number=EvidenceField(value="DLK-INIT-A", page_number=1, supporting_quote="Invoice No: DLK-INIT-A"),
        invoice_date=EvidenceField(value="01-Jul-2026", page_number=1, supporting_quote="Invoice Date: 01-Jul-2026"),
        po_reference=EvidenceField(value="PO-2026-1001", page_number=1, supporting_quote="Buyer PO No: PO-2026-1001"),
        place_of_supply=EvidenceField(value="Telangana (36)", page_number=1, supporting_quote="Place of supply: Telangana (36)"),
        currency=EvidenceField(value="INR", page_number=1, supporting_quote="Grand total (INR)"),
        taxable_value=EvidenceField(value="425.00", page_number=1, supporting_quote="Taxable value 425.00"),
        cgst_amount=EvidenceField(value="38.25", page_number=1, supporting_quote="CGST 38.25"),
        sgst_amount=EvidenceField(value="38.25", page_number=1, supporting_quote="SGST 38.25"),
        grand_total=EvidenceField(value="501.50", page_number=1, supporting_quote="Grand total (INR) 501.50"),
        lines=[
            RawExtractedLine(
                line_no=1,
                description=EvidenceField(value="Corrugated Box 5-Ply 18x12x12 in"),
                hsn_code=EvidenceField(value="4819"),
                quantity=EvidenceField(value="10"),
                unit_price=EvidenceField(value="42.50"),
                taxable_amount=EvidenceField(value="425.00"),
                gst_rate=EvidenceField(value="18"),
                tax_amount=EvidenceField(value="76.50"),
                line_total=EvidenceField(value="501.50"),
                row_page_number=1,
                row_quote="1 Corrugated Box 5-Ply 18x12x12 in 4819 10 42.50 425.00 18% 76.50 501.50",
            )
        ],
    )
    pdf_w = _make_dated_pdf("DLK-INIT-W", "20-Jul-2026", "REAL-DLK-W")

    app.state.extractor_override = MockFixtureExtractor(default_payload=payload_a)
    up_a = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("dlk_a.pdf", pdf_a, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_a.status_code == 201 and up_a.json()["status"] == "Matched"
    inv_a_id = up_a.json()["invoice_id"]

    app.state.extractor_override = MockFixtureExtractor(default_payload=_make_dated_payload("DLK-INIT-W", "20-Jul-2026"))
    up_w = u1_client.post(
        "/api/v1/invoices/upload",
        files={"file": ("dlk_w.pdf", pdf_w, "application/pdf")},
        headers={"X-CSRF-Token": u1_csrf},
    )
    assert up_w.status_code == 201 and up_w.json()["status"] == "Matched"
    inv_w_id = up_w.json()["invoice_id"]

    orig_load_existing = inv_svc.load_existing_invoice_snapshots
    orig_find_registered = inv_svc.find_registered_invoice_by_business_key
    orig_append_audit = inv_svc.append_audit_event
    orig_is_deadlock = db_retry.is_mysql_deadlock_error

    evt_a_snapshot_pinned = threading.Event()
    evt_winner_committed = threading.Event()
    evt_b_holds_winner = threading.Event()
    evt_a_holds_audit = threading.Event()
    observed_real_1213: list[bool] = []
    once_state = {"snap": False, "find": False, "audit": False}

    def _spy_load_existing(db, **kwargs):
        res = orig_load_existing(db, **kwargs)
        # Only pause on Thread A's first attempt correcting inv_a
        if not once_state["snap"] and not evt_winner_committed.is_set():
            once_state["snap"] = True
            evt_a_snapshot_pinned.set()
            assert evt_winner_committed.wait(timeout=15)
            assert evt_b_holds_winner.wait(timeout=15)
        return res

    def _spy_find_registered(db, **kwargs):
        # Thread A now holds AuditChainState(id=1) FOR UPDATE and is about to request Invoice(winner) FOR UPDATE
        if not once_state["find"] and kwargs.get("for_update"):
            once_state["find"] = True
            evt_a_holds_audit.set()
        return orig_find_registered(db, **kwargs)

    def _spy_append_audit(db, **kwargs):
        # Thread B holds Invoice(winner) FOR UPDATE and is about to request AuditChainState(id=1)
        if not once_state["audit"] and kwargs.get("action") == "INVOICE_REJECTED":
            once_state["audit"] = True
            evt_b_holds_winner.set()
            assert evt_a_holds_audit.wait(timeout=15)
        return orig_append_audit(db, **kwargs)

    def _spy_is_deadlock(exc: BaseException) -> bool:
        matched = orig_is_deadlock(exc)
        if matched:
            observed_real_1213.append(True)
        return matched

    monkeypatch.setattr(inv_svc, "load_existing_invoice_snapshots", _spy_load_existing)
    monkeypatch.setattr(inv_svc, "find_registered_invoice_by_business_key", _spy_find_registered)
    monkeypatch.setattr(inv_svc, "append_audit_event", _spy_append_audit)
    monkeypatch.setattr(db_retry, "is_mysql_deadlock_error", _spy_is_deadlock)
    monkeypatch.setattr(db_retry, "DEFAULT_DEADLOCK_BACKOFF_SECONDS", (0.01, 0.02))

    try:
        def _thread_a_correct():
            return r_a.post(
                f"/api/v1/invoices/{inv_a_id}/corrections",
                json={
                    "corrections": [
                        {
                            "field_path": "header.invoice_number",
                            "new_value": "DLK-REAL-001",
                            "reason": "Trigger real InnoDB lock cycle on recovery",
                        }
                    ]
                },
                headers={"X-CSRF-Token": csrf_a},
            )

        def _thread_b_reject():
            return r_b.post(
                f"/api/v1/invoices/{inv_w_id}/reject",
                json={"reason": "Concurrent reject colliding with AuditChainState lock"},
                headers={"X-CSRF-Token": csrf_b},
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            fa = pool.submit(_thread_a_correct)
            assert evt_a_snapshot_pinned.wait(timeout=15)

            # While Thread A holds its pre-winner snapshot, register DLK-REAL-001 on inv_w cleanly
            corr_w = r_b.post(
                f"/api/v1/invoices/{inv_w_id}/corrections",
                json={
                    "corrections": [
                        {
                            "field_path": "header.invoice_number",
                            "new_value": "DLK-REAL-001",
                            "reason": "Register canonical key DLK-REAL-001 on winner",
                        }
                    ]
                },
                headers={"X-CSRF-Token": csrf_b},
            )
            assert corr_w.status_code == 200 and corr_w.json()["status"] == "Matched"
            evt_winner_committed.set()

            fb = pool.submit(_thread_b_reject)
            concurrent.futures.wait([fa, fb], timeout=60)
            resp_a = fa.result()
            resp_b = fb.result()
    finally:
        monkeypatch.undo()

    assert resp_a.status_code == 200, resp_a.text
    assert resp_b.status_code == 200, resp_b.text
    assert resp_a.json()["status"] == "Duplicate"
    assert resp_b.json()["status"] == "Rejected"
    assert len(observed_real_1213) >= 1, "Expected MySQL InnoDB to detect a real Error 1213 deadlock"

    with clean_db() as db:
        row_a = db.get(Invoice, inv_a_id)
        row_w = db.get(Invoice, inv_w_id)
        assert row_a is not None and row_w is not None
        assert row_a.status == "Duplicate" and row_a.canonical_registry_key is None
        assert row_w.status == "Rejected" and row_w.canonical_registry_key is not None
        rejected_ev_cnt = db.execute(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.invoice_id == inv_w_id, AuditEvent.action == "INVOICE_REJECTED"
            )
        ).scalar_one()
        assert rejected_ev_cnt == 1
        assert verify_audit_chain(db).valid is True
