"""Live MySQL 8 integration tests for Stage 4 versioned extraction persistence, concurrency, and rollback."""

from __future__ import annotations

import concurrent.futures
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core.security import hash_password, sha256_hex
from app.db.models.audit import AuditChainState, AuditEvent
from app.db.models.auth import Role, User, UserRole
from app.db.models.invoices import (
    ExtractionAttempt,
    ExtractionFieldEvidence,
    Invoice,
    InvoiceLine,
    UploadedDocument,
)
from app.db.repositories import extraction_repository
from app.db.repositories.extraction_repository import persist_extraction_result
from app.extraction.llm_adapter import MockFixtureExtractor
from app.extraction.pipeline import run_extraction_pipeline
from app.lifecycle.audit_service import verify_audit_chain
from app.schemas.extraction import RawExtractionEnvelope
from tests.extraction.test_evidence_grounding import _build_valid_s01_payload

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_ZIP_PATH = PROJECT_ROOT / "invoice_agent_test_data.zip"


def _s01_pdf_bytes() -> bytes:
    with zipfile.ZipFile(TEST_ZIP_PATH) as zf:
        return zf.read("pdfs/S01_invoice_SBP-26-27-0417.pdf")


def _seed_base_invoice(db, *, suffix: str) -> tuple[User, Invoice, bytes]:
    raw_pdf = _s01_pdf_bytes()
    file_sha = sha256_hex(raw_pdf + suffix.encode("utf-8"))

    uploader = User(
        username=f"stage4_uploader_{suffix}",
        email=f"stage4_uploader_{suffix}@deccanretail.local",
        password_hash=hash_password("UploaderPass123!"),
        is_active=True,
    )
    role_up = db.execute(select(Role).where(Role.name == "Uploader")).scalar_one_or_none()
    if role_up is None:
        role_up = Role(name="Uploader", description="Upload supplier invoices")
        db.add(role_up)
        db.flush()
    db.add(uploader)
    db.flush()
    db.add(UserRole(user_id=uploader.id, role_id=role_up.id))

    doc = UploadedDocument(
        file_sha256=file_sha,
        original_filename=f"S01_{suffix}.pdf",
        storage_path=f"data/uploads/2026/12/{file_sha}.pdf",
        mime_type="application/pdf",
        file_size_bytes=len(raw_pdf),
        uploaded_by=uploader.id,
    )
    db.add(doc)
    db.flush()

    invoice = Invoice(
        document_id=doc.id,
        uploaded_by=uploader.id,
        status="Uploaded",
    )
    db.add(invoice)
    db.flush()
    return uploader, invoice, raw_pdf


def test_versioned_extraction_attempts_preserve_history_in_mysql(clean_db):
    with clean_db() as db:
        uploader, invoice, raw_pdf = _seed_base_invoice(db, suffix="seq")

        # Attempt 1: first-time LLM failure -> Extraction Failed
        failed_env = RawExtractionEnvelope(
            succeeded=False,
            provider="mock",
            model_name="mock-fixture-v1",
            retry_count=2,
            latency_ms=45,
            failure_category="TIMEOUT",
            error_message="Simulated timeout during extraction.",
        )
        res1, _ = run_extraction_pipeline(
            raw_pdf,
            filename="S01.pdf",
            extractor=MockFixtureExtractor(handler=lambda _d: failed_env),
            invoice_id=invoice.id,
        )
        att1 = persist_extraction_result(db, invoice=invoice, result=res1, actor_id=uploader.id, actor_role_snapshot="Uploader")
        assert att1.attempt_no == 1
        assert att1.status == "Failed"
        assert invoice.status == "Extraction Failed"
        assert invoice.current_extraction_attempt_id == att1.id

        # Attempt 2: reprocessing succeeds with 1 ungrounded field -> Needs Review
        bad_payload = _build_valid_s01_payload()
        bad_payload.grand_total.supporting_quote = "Wrong quote"
        res2, _ = run_extraction_pipeline(
            raw_pdf,
            filename="S01.pdf",
            extractor=MockFixtureExtractor(default_payload=bad_payload),
            invoice_id=invoice.id,
        )
        att2 = persist_extraction_result(db, invoice=invoice, result=res2, actor_id=uploader.id, actor_role_snapshot="Uploader")
        assert att2.attempt_no == 2
        assert att2.status == "Succeeded"
        assert invoice.status == "Needs Review"
        assert invoice.is_preliminary is True
        assert invoice.grand_total == Decimal("162250.00")

        # Attempt 3: clean grounded extraction -> Extracting ready for matching, archives v1 lines cleanly
        res3, _ = run_extraction_pipeline(
            raw_pdf,
            filename="S01.pdf",
            extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
            invoice_id=invoice.id,
        )
        att3 = persist_extraction_result(db, invoice=invoice, result=res3, actor_id=uploader.id, actor_role_snapshot="Uploader")
        db.commit()

        attempts = db.execute(
            select(ExtractionAttempt).where(ExtractionAttempt.invoice_id == invoice.id).order_by(ExtractionAttempt.attempt_no)
        ).scalars().all()
        assert [a.attempt_no for a in attempts] == [1, 2, 3]
        assert att3.id == invoice.current_extraction_attempt_id
        assert invoice.status == "Extracting"
        assert invoice.is_preliminary is False

        v1_lines = db.execute(
            select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id, InvoiceLine.version_no == 1)
        ).scalars().all()
        v2_lines = db.execute(
            select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id, InvoiceLine.version_no == 2)
        ).scalars().all()
        assert len(v1_lines) == 3 and all(not ln.is_active for ln in v1_lines)
        assert len(v2_lines) == 3 and all(ln.is_active for ln in v2_lines)

        att2_evidence = db.execute(
            select(ExtractionFieldEvidence).where(
                ExtractionFieldEvidence.extraction_attempt_id == att2.id,
                ExtractionFieldEvidence.field_path == "header.grand_total",
            )
        ).scalar_one()
        att3_evidence = db.execute(
            select(ExtractionFieldEvidence).where(
                ExtractionFieldEvidence.extraction_attempt_id == att3.id,
                ExtractionFieldEvidence.field_path == "header.grand_total",
            )
        ).scalar_one()
        assert att2_evidence.grounding_status == "Failed"
        assert att3_evidence.grounding_status == "Verified"
        assert verify_audit_chain(db).valid is True


def test_failed_reextraction_preserves_prior_successful_data_in_mysql(clean_db):
    with clean_db() as db:
        uploader, invoice, raw_pdf = _seed_base_invoice(db, suffix="protect")

        # Attempt 1 succeeds cleanly
        res_ok, _ = run_extraction_pipeline(
            raw_pdf,
            filename="S01.pdf",
            extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
            invoice_id=invoice.id,
        )
        att_ok = persist_extraction_result(db, invoice=invoice, result=res_ok, actor_id=uploader.id, actor_role_snapshot="Uploader")
        db.commit()

        assert invoice.current_extraction_attempt_id == att_ok.id
        assert invoice.status == "Extracting"
        assert invoice.grand_total == Decimal("162250.00")

        # Attempt 2 fails during reprocessing
        failed_env = RawExtractionEnvelope(
            succeeded=False,
            provider="mock",
            model_name="mock-fixture-v1",
            retry_count=1,
            latency_ms=30,
            failure_category="PROVIDER_ERROR",
            error_message="Simulated transient provider failure on reprocess.",
        )
        res_fail, _ = run_extraction_pipeline(
            raw_pdf,
            filename="S01.pdf",
            extractor=MockFixtureExtractor(handler=lambda _d: failed_env),
            invoice_id=invoice.id,
        )
        att_fail = persist_extraction_result(db, invoice=invoice, result=res_fail, actor_id=uploader.id, actor_role_snapshot="Uploader")
        db.commit()

        db.refresh(invoice)
        # Failed attempt is recorded as attempt_no=2, but previous successful pointer, status, header & active lines stay intact!
        assert att_fail.attempt_no == 2
        assert att_fail.status == "Failed"
        assert invoice.current_extraction_attempt_id == att_ok.id
        assert invoice.status == "Extracting"
        assert invoice.is_preliminary is False
        assert invoice.grand_total == Decimal("162250.00")

        active_lines = db.execute(
            select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id, InvoiceLine.is_active.is_(True))
        ).scalars().all()
        assert len(active_lines) == 3
        assert all(ln.extraction_attempt_id == att_ok.id for ln in active_lines)

        ev_latest = db.execute(
            select(AuditEvent).where(AuditEvent.invoice_id == invoice.id).order_by(AuditEvent.sequence_no.desc()).limit(1)
        ).scalar_one()
        assert ev_latest.action == "EXTRACTION_FAILED"
        assert ev_latest.after_json is not None
        assert ev_latest.after_json.get("preserved_prior_attempt_id") == att_ok.id
        assert verify_audit_chain(db).valid is True


def test_concurrent_reprocessing_serializes_attempts_and_active_line_versions(clean_db):
    with clean_db() as db:
        uploader, invoice, raw_pdf = _seed_base_invoice(db, suffix="conc")
        invoice_id = invoice.id
        uploader_id = uploader.id
        db.commit()

    res_a, _ = run_extraction_pipeline(
        raw_pdf,
        filename="S01.pdf",
        extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
        invoice_id=invoice_id,
    )
    res_b, _ = run_extraction_pipeline(
        raw_pdf,
        filename="S01.pdf",
        extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
        invoice_id=invoice_id,
    )

    def _worker(res):
        with clean_db() as worker_db:
            inv = worker_db.get(Invoice, invoice_id)
            assert inv is not None
            att = persist_extraction_result(
                worker_db,
                invoice=inv,
                result=res,
                actor_id=uploader_id,
                actor_role_snapshot="Uploader",
            )
            worker_db.commit()
            return att.attempt_no

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_worker, res_a)
        f2 = pool.submit(_worker, res_b)
        attempt_nos = sorted([f1.result(), f2.result()])

    assert attempt_nos == [1, 2]

    with clean_db() as verify_db:
        lines = verify_db.execute(
            select(InvoiceLine).where(InvoiceLine.invoice_id == invoice_id)
        ).scalars().all()
        active_versions = {ln.version_no for ln in lines if ln.is_active}
        inactive_versions = {ln.version_no for ln in lines if not ln.is_active}
        assert len(active_versions) == 1
        assert len(inactive_versions) == 1
        assert active_versions != inactive_versions
        assert sum(1 for ln in lines if ln.is_active) == 3
        assert verify_audit_chain(verify_db).valid is True


def test_mid_persistence_failure_rolls_back_all_extraction_and_audit_rows(clean_db, monkeypatch):
    with clean_db() as db:
        uploader, invoice, raw_pdf = _seed_base_invoice(db, suffix="rollback")
        invoice_id = invoice.id
        uploader_id = uploader.id
        db.commit()

    res, _ = run_extraction_pipeline(
        raw_pdf,
        filename="S01.pdf",
        extractor=MockFixtureExtractor(default_payload=_build_valid_s01_payload()),
        invoice_id=invoice_id,
    )

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated mid-transaction audit failure")

    monkeypatch.setattr(extraction_repository, "append_audit_event", _boom)

    with clean_db() as db:
        inv = db.get(Invoice, invoice_id)
        assert inv is not None
        with pytest.raises(RuntimeError, match="Simulated mid-transaction audit failure"):
            persist_extraction_result(
                db,
                invoice=inv,
                result=res,
                actor_id=uploader_id,
                actor_role_snapshot="Uploader",
            )
        db.rollback()

    with clean_db() as check_db:
        assert check_db.execute(select(func.count(ExtractionAttempt.id)).where(ExtractionAttempt.invoice_id == invoice_id)).scalar_one() == 0
        assert check_db.execute(select(func.count(ExtractionFieldEvidence.id)).where(ExtractionFieldEvidence.invoice_id == invoice_id)).scalar_one() == 0
        assert check_db.execute(select(func.count(InvoiceLine.id)).where(InvoiceLine.invoice_id == invoice_id)).scalar_one() == 0
        assert check_db.execute(select(func.count(AuditEvent.id)).where(AuditEvent.invoice_id == invoice_id)).scalar_one() == 0
        chain_state = check_db.get(AuditChainState, 1)
        assert chain_state is not None and chain_state.current_sequence_no == 0
        refreshed_inv = check_db.get(Invoice, invoice_id)
        assert refreshed_inv is not None and refreshed_inv.status == "Uploaded"
        assert refreshed_inv.current_extraction_attempt_id is None
