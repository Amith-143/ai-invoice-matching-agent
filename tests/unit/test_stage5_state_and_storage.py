"""Offline Stage 5 unit tests for private storage, lifecycle state machine, schemas, and PO confirmation."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.auth.service import AuthContext, AuthError
from app.core.config import Settings
from app.db.models.auth import User, UserSession
from app.lifecycle.invoice_service import (
    apply_field_corrections,
    approve_invoice,
    get_global_audit_logs,
    get_invoice_list,
    override_price_variance_blocker,
    reject_invoice,
    upload_and_process_invoice,
)
from app.lifecycle.state_machine import WorkflowError, ensure_not_terminal, validate_transition
from app.lifecycle.storage import (
    StoragePathError,
    build_storage_key,
    delete_stored_pdf,
    read_stored_pdf_bytes,
    resolve_storage_path,
    store_pdf_bytes,
)
from app.matching.contracts import InvoiceLineInput, PoLineSnapshot, ToleranceConfig
from app.matching.item_identity import resolve_invoice_line_to_po
from app.schemas.invoice_api import (
    ApplyCorrectionsRequest,
    CreateOverrideRequest,
    InvoiceDetailDto,
    InvoiceLineDto,
    RejectInvoiceRequest,
    UploadedDocumentSummaryDto,
)


def test_storage_path_traversal_and_atomic_write(tmp_path):
    cfg = Settings(APP_ENV="test", UPLOAD_STORAGE_DIR=tmp_path / "private_uploads")
    digest = "a" * 64
    key = build_storage_key(digest, now=datetime(2026, 12, 11, tzinfo=timezone.utc))
    assert key == f"2026/12/{digest}.pdf"

    stored_key, created_new = store_pdf_bytes(
        cfg, file_sha256=digest, raw_bytes=b"%PDF-1.4\ntest", now=datetime(2026, 12, 11, tzinfo=timezone.utc)
    )
    assert stored_key == key
    assert created_new is True
    assert read_stored_pdf_bytes(cfg, stored_key) == b"%PDF-1.4\ntest"

    dup_key, dup_created = store_pdf_bytes(
        cfg, file_sha256=digest, raw_bytes=b"%PDF-1.4\ntest", now=datetime(2026, 12, 11, tzinfo=timezone.utc)
    )
    assert dup_key == key
    assert dup_created is False

    delete_stored_pdf(cfg, stored_key)
    with pytest.raises(FileNotFoundError):
        read_stored_pdf_bytes(cfg, stored_key)

    with pytest.raises(StoragePathError):
        resolve_storage_path(cfg, "../../etc/passwd")
    with pytest.raises(StoragePathError):
        resolve_storage_path(cfg, "C:\\Windows\\system32\\cmd.exe")
    with pytest.raises(StoragePathError):
        resolve_storage_path(cfg, "/abs/path.pdf")
    with pytest.raises(StoragePathError):
        build_storage_key("../../../evil")


def test_storage_concurrent_store_and_win32_extended_prefix_consistency(tmp_path):
    """Concurrent identical-SHA stores and short/extended path resolution must not raise StoragePathError."""
    import concurrent.futures
    import os
    from app.lifecycle.storage import _normalize_resolved_path

    norm_base = _normalize_resolved_path(tmp_path / "private_uploads")
    if os.name == "nt":
        ext_cand = _normalize_resolved_path(type(tmp_path)(f"\\\\?\\{tmp_path / 'private_uploads' / '2026' / '12' / ('c'*64 + '.pdf')}"))
        assert ext_cand.is_relative_to(norm_base)

    digest = "c" * 64
    for idx in range(25):
        cfg = Settings(APP_ENV="test", UPLOAD_STORAGE_DIR=tmp_path / f"run_{idx}" / "uploads")
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(store_pdf_bytes, cfg, file_sha256=digest, raw_bytes=b"%PDF-1.4\nconcurrent")
            f2 = pool.submit(store_pdf_bytes, cfg, file_sha256=digest, raw_bytes=b"%PDF-1.4\nconcurrent")
            res1, res2 = f1.result(), f2.result()
        assert res1[0] == res2[0]
        assert sorted([res1[1], res2[1]]) == [False, True]


def test_lifecycle_state_machine_enforces_valid_and_terminal_transitions():
    validate_transition("Uploaded", "Extracting")
    validate_transition("Extracting", "Matched")
    validate_transition("Flagged", "Matched")
    validate_transition("Matched", "Approved")

    with pytest.raises(WorkflowError) as exc_jump:
        validate_transition("Needs Review", "Approved")
    assert exc_jump.value.status_code == 409
    assert exc_jump.value.error_code == "INVALID_STATE_TRANSITION"

    for terminal in ("Approved", "Rejected", "Duplicate"):
        with pytest.raises(WorkflowError) as exc_term:
            ensure_not_terminal(terminal, action="modify")
        assert exc_term.value.status_code == 409
        assert exc_term.value.error_code == "INVALID_STATE_TRANSITION"


def test_stage5_response_schemas_serialize_money_as_decimal_strings():
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    detail = InvoiceDetailDto(
        id=1,
        status="Matched",
        is_preliminary=False,
        uploaded_by=10,
        taxable_value=Decimal("137500.00"),
        cgst_amount=Decimal("12375.00"),
        sgst_amount=Decimal("12375.00"),
        igst_amount=Decimal("0.00"),
        round_off_amount=Decimal("-0.50"),
        grand_total=Decimal("162249.50"),
        created_at=now,
        updated_at=now,
        document=UploadedDocumentSummaryDto(
            id=1,
            file_sha256="b" * 64,
            original_filename="inv.pdf",
            mime_type="application/pdf",
            file_size_bytes=1234,
            page_count=1,
            uploaded_by=10,
            uploaded_at=now,
        ),
        lines=[
            InvoiceLineDto(
                id=1,
                version_no=1,
                line_no=1,
                line_type="ITEM",
                item_name="Corrugated Box",
                qty=Decimal("1000.0000"),
                unit_price=Decimal("42.5000"),
                gst_rate=Decimal("18.00"),
                taxable_amount=Decimal("42500.00"),
                tax_amount=Decimal("7650.00"),
                line_total=Decimal("50150.00"),
                is_human_corrected=False,
                is_active=True,
            )
        ],
    )
    dumped = detail.model_dump(mode="json")
    assert dumped["taxable_value"] == "137500.00"
    assert dumped["round_off_amount"] == "-0.50"
    assert dumped["grand_total"] == "162249.50"
    assert dumped["lines"][0]["qty"] == "1000.0000"
    assert dumped["lines"][0]["unit_price"] == "42.5000"
    assert dumped["lines"][0]["line_total"] == "50150.00"


def test_stage5_request_schemas_reject_blank_reasons_and_extra_fields():
    with pytest.raises(ValidationError):
        ApplyCorrectionsRequest(corrections=[{"field_path": "header.po_reference", "new_value": "PO-1", "reason": "   "}])
    with pytest.raises(ValidationError):
        CreateOverrideRequest(matching_finding_id=1, reason="valid reason", evidence_note="   ")
    with pytest.raises(ValidationError):
        RejectInvoiceRequest(reason="  ")


def test_human_confirmed_po_line_binding_resolves_fuzzy_line():
    po_lines = (
        PoLineSnapshot(101, 1, "SKU-A4-75", "A4 Copier Paper 75 GSM (Ream of 500)", "4802", Decimal("100"), Decimal("265.00"), Decimal("12.00")),
        PoLineSnapshot(102, 2, "SKU-A4-80", "A4 Copier Paper 80 GSM (Ream of 500)", "4802", Decimal("50"), Decimal("295.00"), Decimal("12.00")),
    )
    ambig_line = InvoiceLineInput(
        line_no=1,
        line_type="ITEM",
        item_code=None,
        item_name="A4 Copier Paper 75 GSM Ream 500",
        hsn_code="4802",
        qty=Decimal("10"),
        unit_price=Decimal("265.00"),
        gst_rate=Decimal("12.00"),
        taxable_amount=Decimal("2650.00"),
        tax_amount=Decimal("318.00"),
        line_total=Decimal("2968.00"),
    )
    res_before, matched_before, findings_before = resolve_invoice_line_to_po(ambig_line, po_lines, ToleranceConfig())
    assert matched_before is None
    assert res_before.identity_status == "FUZZY_CANDIDATE"
    assert any(f.finding_code == "FUZZY_ITEM_CANDIDATE" for f in findings_before)

    confirmed_line = InvoiceLineInput(
        **{**ambig_line.__dict__, "confirmed_po_line_id": 101}
    )
    res_after, matched_after, findings_after = resolve_invoice_line_to_po(confirmed_line, po_lines, ToleranceConfig())
    assert matched_after is not None and matched_after.id == 101
    assert res_after.identity_status == "EXACT_NAME"
    assert findings_after == []

    # Same SKU + compatible description -> EXACT_CODE
    matching_sku_line = InvoiceLineInput(
        **{**ambig_line.__dict__, "item_code": "SKU-A4-75", "confirmed_po_line_id": 101}
    )
    res_sku, matched_sku, findings_sku = resolve_invoice_line_to_po(matching_sku_line, po_lines, ToleranceConfig())
    assert matched_sku is not None and matched_sku.id == 101
    assert res_sku.identity_status == "EXACT_CODE"
    assert findings_sku == []

    # Conflicting explicit SKU cannot be overridden via confirmed_po_line_id:
    # SKU-A4-80 does not match line 101 (SKU-A4-75), so confirmation is ignored and SKU-A4-80 resolves to line 102
    conflict_sku_line = InvoiceLineInput(
        **{**ambig_line.__dict__, "item_code": "SKU-A4-80", "confirmed_po_line_id": 101}
    )
    res_conflict, matched_conflict, _findings_conflict = resolve_invoice_line_to_po(
        conflict_sku_line, po_lines, ToleranceConfig()
    )
    assert matched_conflict is not None and matched_conflict.id == 102
    assert res_conflict.matched_po_line_id == 102

    # Unknown explicit SKU cannot bind line 101 even with confirmed_po_line_id=101 -> ITEM_ABSENT_FROM_PO
    absent_sku_line = InvoiceLineInput(
        **{**ambig_line.__dict__, "item_code": "SKU-UNKNOWN", "confirmed_po_line_id": 101}
    )
    res_abs, matched_abs, findings_abs = resolve_invoice_line_to_po(
        absent_sku_line, po_lines, ToleranceConfig()
    )
    assert matched_abs is None
    assert res_abs.matched_po_line_id is None
    assert any(f.finding_code == "ITEM_ABSENT_FROM_PO" for f in findings_abs)

    # Materially different description (<60 similarity) fails identity even with confirmed_po_line_id
    bad_desc_line = InvoiceLineInput(
        **{
            **ambig_line.__dict__,
            "item_code": None,
            "item_name": "Industrial Steel Drum 200L",
            "confirmed_po_line_id": 101,
        }
    )
    res_desc, matched_desc, findings_desc = resolve_invoice_line_to_po(
        bad_desc_line, po_lines, ToleranceConfig()
    )
    assert matched_desc is None
    assert res_desc.matched_po_line_id is None
    assert res_desc.identity_status == "FUZZY_CANDIDATE"
    assert any(f.finding_code == "ITEM_DESCRIPTION_MISMATCH" for f in findings_desc)

    # Mismatched HSN fails identity even with confirmed_po_line_id
    bad_hsn_line = InvoiceLineInput(
        **{**ambig_line.__dict__, "hsn_code": "9608", "confirmed_po_line_id": 101}
    )
    res_hsn, matched_hsn, findings_hsn = resolve_invoice_line_to_po(
        bad_hsn_line, po_lines, ToleranceConfig()
    )
    assert matched_hsn is None
    assert res_hsn.matched_po_line_id is None
    assert res_hsn.identity_status == "FUZZY_CANDIDATE"
    assert any(f.finding_code == "ITEM_HSN_PO_MISMATCH" for f in findings_hsn)


def _dummy_auth_ctx(user_id: int, username: str, roles: tuple[str, ...]) -> AuthContext:
    return AuthContext(
        user=User(id=user_id, username=username, email=f"{username}@example.com", password_hash="x", is_active=True),
        roles=frozenset(roles),
        session=UserSession(
            id="0" * 64,
            user_id=user_id,
            csrf_token_hash="0" * 64,
            expires_at=datetime.now(timezone.utc),
        ),
        csrf_token="csrf",
    )


def test_service_layer_rbac_blocks_unauthorized_calls_directly(tmp_path):
    cfg = Settings(APP_ENV="test", UPLOAD_STORAGE_DIR=tmp_path / "u")
    admin_only = _dummy_auth_ctx(1, "admin_only", ("Admin",))
    uploader_only = _dummy_auth_ctx(2, "uploader_only", ("Uploader",))
    reviewer_only = _dummy_auth_ctx(3, "reviewer_only", ("Reviewer",))
    no_roles = _dummy_auth_ctx(4, "no_roles", ())

    for fn_call in (
        lambda: upload_and_process_invoice(None, auth_ctx=reviewer_only, settings=cfg, filename="a.pdf", content_type="application/pdf", raw_bytes=b"%PDF-1.4"),
        lambda: upload_and_process_invoice(None, auth_ctx=admin_only, settings=cfg, filename="a.pdf", content_type="application/pdf", raw_bytes=b"%PDF-1.4"),
        lambda: apply_field_corrections(None, auth_ctx=uploader_only, settings=cfg, invoice_id=1, payload=ApplyCorrectionsRequest(corrections=[{"field_path": "header.po_reference", "new_value": "PO-1", "reason": "fix"}])),
        lambda: apply_field_corrections(None, auth_ctx=admin_only, settings=cfg, invoice_id=1, payload=ApplyCorrectionsRequest(corrections=[{"field_path": "header.po_reference", "new_value": "PO-1", "reason": "fix"}])),
        lambda: override_price_variance_blocker(None, auth_ctx=uploader_only, invoice_id=1, matching_finding_id=1, reason="valid reason", evidence_note="note"),
        lambda: approve_invoice(None, auth_ctx=admin_only, settings=cfg, invoice_id=1),
        lambda: approve_invoice(None, auth_ctx=uploader_only, settings=cfg, invoice_id=1),
        lambda: reject_invoice(None, auth_ctx=admin_only, invoice_id=1, reason="nope"),
        lambda: get_global_audit_logs(None, auth_ctx=reviewer_only),
        lambda: get_global_audit_logs(None, auth_ctx=uploader_only),
        lambda: get_invoice_list(None, auth_ctx=no_roles),
    ):
        with pytest.raises(AuthError) as exc_info:
            fn_call()
        assert exc_info.value.status_code == 403
        assert exc_info.value.error_code == "INSUFFICIENT_ROLE"
