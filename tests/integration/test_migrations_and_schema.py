"""Integration tests verifying Alembic migrations, all 22 MySQL tables, FKs, unique keys, and HSN checks."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.decimal_utils import normalize_invoice_number
from app.db.base import Base
from app.db.models.audit import AuditChainState
from app.db.models.auth import Role, SystemConfig
from app.db.models.invoices import Invoice, UploadedDocument
from app.db.models.masters import HsnRate, PurchaseOrder, Vendor

pytestmark = pytest.mark.integration

EXPECTED_22_TABLES = {
    "users",
    "roles",
    "user_roles",
    "user_sessions",
    "system_config",
    "vendors",
    "hsn_rates",
    "purchase_orders",
    "po_lines",
    "delivery_notes",
    "dn_lines",
    "uploaded_documents",
    "invoices",
    "invoice_lines",
    "extraction_attempts",
    "extraction_field_evidence",
    "matching_runs",
    "matching_findings",
    "field_corrections",
    "blocker_overrides",
    "audit_events",
    "audit_chain_state",
}


def test_all_22_tables_and_seeded_defaults_exist(migrator_engine, clean_db) -> None:
    inspector = inspect(migrator_engine)
    db_tables = set(inspector.get_table_names()) - {"alembic_version"}
    assert db_tables == EXPECTED_22_TABLES
    assert set(Base.metadata.tables.keys()) == EXPECTED_22_TABLES

    with clean_db() as db:
        role_names = {r.name for r in db.query(Role).all()}
        assert role_names == {"Uploader", "Receiver", "Reviewer", "Admin"}

        cfg_keys = {c.config_key for c in db.query(SystemConfig).all()}
        assert {
            "price_tolerance_pct",
            "price_tolerance_floor",
            "line_arithmetic_tolerance",
            "invoice_total_tolerance",
            "max_round_off_abs",
            "possible_duplicate_days",
            "rapidfuzz_candidate_threshold",
        }.issubset(cfg_keys)

        chain = db.get(AuditChainState, 1)
        assert chain is not None
        assert chain.current_sequence_no == 0


def test_foreign_key_integrity_enforced(clean_db) -> None:
    with clean_db() as db:
        bad_po = PurchaseOrder(
            po_number="PO-BAD-999",
            vendor_id=999999,
            po_date=date(2026, 11, 1),
            total_before_gst=Decimal("1000.00"),
            bill_to_state_code="36",
            ship_to_state_code="36",
            status="open",
        )
        db.add(bad_po)
        with pytest.raises(IntegrityError):
            db.commit()


def test_hsn_effective_date_constraints(clean_db) -> None:
    with clean_db() as db:
        valid_hsn = HsnRate(
            hsn_code="7326",
            description="Steel storage racks",
            gst_rate=Decimal("18.00"),
            effective_from=date(2025, 1, 1),
            effective_to=None,
        )
        db.add(valid_hsn)
        db.commit()

        # Invalid window: effective_to < effective_from violates CHECK
        bad_window = HsnRate(
            hsn_code="4819",
            description="Boxes",
            gst_rate=Decimal("18.00"),
            effective_from=date(2026, 6, 1),
            effective_to=date(2026, 5, 1),
        )
        db.add(bad_window)
        with pytest.raises((IntegrityError, OperationalError)):
            db.commit()
        db.rollback()

        # Duplicate (hsn_code, effective_from) violates UNIQUE
        dup_start = HsnRate(
            hsn_code="7326",
            description="Duplicate start",
            gst_rate=Decimal("28.00"),
            effective_from=date(2025, 1, 1),
        )
        db.add(dup_start)
        with pytest.raises(IntegrityError):
            db.commit()


def test_duplicate_registry_and_sha256_constraints(clean_db, seed_users) -> None:
    uid = seed_users["uploader1"]
    with clean_db() as db:
        vendor = Vendor(
            name="Sri Balaji Packaging Industries",
            gstin="36ABBFS7731M1ZR",
            state_name="Telangana",
            state_code="36",
        )
        db.add(vendor)
        db.flush()

        doc1 = UploadedDocument(
            file_sha256="a" * 64,
            original_filename="inv1.pdf",
            storage_path="data/uploads/2026/12/" + "a" * 64 + ".pdf",
            mime_type="application/pdf",
            file_size_bytes=3328,
            page_count=1,
            uploaded_by=uid,
        )
        doc2 = UploadedDocument(
            file_sha256="b" * 64,
            original_filename="inv2.pdf",
            storage_path="data/uploads/2026/12/" + "b" * 64 + ".pdf",
            mime_type="application/pdf",
            file_size_bytes=3327,
            page_count=1,
            uploaded_by=uid,
        )
        db.add_all([doc1, doc2])
        db.flush()

        norm = normalize_invoice_number("sbp / 26-27 / 0417")
        inv1 = Invoice(
            document_id=doc1.id,
            uploaded_by=uid,
            vendor_id=vendor.id,
            invoice_number_raw="SBP/26-27/0417",
            normalized_invoice_number=norm,
            status="Rejected",  # Rejected invoices MUST remain registered against duplicates
        )
        db.add(inv1)
        db.commit()
        db.refresh(inv1)
        assert inv1.canonical_registry_key == f"{vendor.id}:SBP/26-27/0417"

        # Attempting a non-Duplicate second active/matched invoice for same vendor+number fails UNIQUE
        inv_conflict = Invoice(
            document_id=doc2.id,
            uploaded_by=uid,
            vendor_id=vendor.id,
            invoice_number_raw="SBP/26-27/0417",
            normalized_invoice_number=norm,
            status="Matched",
        )
        db.add(inv_conflict)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Storing the resubmission explicitly as Duplicate emits NULL key and succeeds cleanly
        inv_dup = Invoice(
            document_id=doc2.id,
            uploaded_by=uid,
            vendor_id=vendor.id,
            invoice_number_raw="SBP/26-27/0417",
            normalized_invoice_number=norm,
            status="Duplicate",
        )
        db.add(inv_dup)
        db.commit()
        db.refresh(inv_dup)
        assert inv_dup.canonical_registry_key is None

        # Duplicate file_sha256 rejected by UNIQUE constraint
        dup_doc = UploadedDocument(
            file_sha256="a" * 64,
            original_filename="copy.pdf",
            storage_path="data/uploads/2026/12/copy.pdf",
            mime_type="application/pdf",
            file_size_bytes=3328,
            uploaded_by=uid,
        )
        db.add(dup_doc)
        with pytest.raises(IntegrityError):
            db.commit()


def test_health_endpoint_live_database(fastapi_app) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(fastapi_app)
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "database": "ok"}


def test_alembic_upgrade_downgrade_upgrade_round_trip(test_settings, migrator_engine) -> None:
    import os
    from pathlib import Path
    from alembic import command
    from alembic.config import Config

    backend_dir = Path(__file__).resolve().parents[2] / "backend"
    os.environ["ALEMBIC_DATABASE_NAME"] = test_settings.DB_TEST_NAME
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    try:
        command.downgrade(alembic_cfg, "base")
        inspector = inspect(migrator_engine)
        remaining = set(inspector.get_table_names()) - {"alembic_version"}
        assert remaining == set()

        command.upgrade(alembic_cfg, "head")
        inspector_after = inspect(migrator_engine)
        restored = set(inspector_after.get_table_names()) - {"alembic_version"}
        assert restored == EXPECTED_22_TABLES
    finally:
        # Ensure schema is at head if anything interrupted
        command.upgrade(alembic_cfg, "head")
