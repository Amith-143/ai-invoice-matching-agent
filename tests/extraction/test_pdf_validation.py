"""Offline tests for Stage 4 PDF safety validation and pdfplumber text extraction."""

from __future__ import annotations

import ctypes
import os
import time
import zipfile
from pathlib import Path

from app.core.config import Settings
from app.extraction.pdf_reader import read_pdf_bytes
from tests.extraction.pdf_test_helpers import (
    blocked_pdf_worker,
    build_bomb_stream_pdf,
    build_objstm_pdf,
    build_rc4_encrypted_pdf,
    build_scanned_image_only_pdf,
    build_text_pdf,
    build_zero_page_pdf,
    crashing_pdf_worker,
)


def _is_os_process_alive(pid: int) -> bool:
    """Return True if an OS process with the given PID is still actively running."""
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) == 0:
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_ZIP_PATH = PROJECT_ROOT / "invoice_agent_test_data.zip"


def test_real_synthetic_invoice_pdfs_s01_to_s07_extract_cleanly():
    with zipfile.ZipFile(TEST_ZIP_PATH) as zf:
        inv_names = sorted(n for n in zf.namelist() if "_invoice_" in n and n.endswith(".pdf"))
        assert len(inv_names) == 7
        for name in inv_names:
            raw = zf.read(name)
            doc, val = read_pdf_bytes(raw, filename=Path(name).name, content_type="application/pdf")
            assert val.is_valid is True, f"{name} failed validation: {val}"
            assert val.layout_reliable is True
            assert val.needs_review is False
            assert val.page_count == 1
            assert doc is not None
            assert len(doc.pages[0].normalized_text) > 200
            assert "TAX INVOICE" in doc.pages[0].normalized_text


def test_multipage_text_pdf_supported():
    pdf_bytes = build_text_pdf(
        [
            ["TAX INVOICE", "Supplier Invoice No: INV-2026-001", "Invoice Date: 10-Nov-2026"],
            ["Continued Line Items", "10 Widget A Qty 5 Rate 100.00 Total 590.00", "Grand total (INR) 590.00"],
            ["Terms and Conditions", "Payment due within 30 days"],
        ]
    )
    doc, val = read_pdf_bytes(pdf_bytes, filename="multi.pdf", content_type="application/pdf")
    assert val.is_valid is True
    assert val.page_count == 3
    assert val.needs_review is False
    assert doc is not None
    assert "INV-2026-001" in doc.pages[0].normalized_text
    assert "Grand total (INR) 590.00" in doc.pages[1].normalized_text
    assert "Payment due within 30 days" in doc.pages[2].normalized_text


def test_empty_file_and_zero_page_pdfs_rejected():
    doc_empty, val_empty = read_pdf_bytes(b"", filename="empty.pdf", content_type="application/pdf")
    assert doc_empty is None
    assert val_empty.is_valid is False
    assert val_empty.rejection_code == "PDF_EMPTY_FILE"

    zero_page_bytes = build_zero_page_pdf()
    doc_zp, val_zp = read_pdf_bytes(zero_page_bytes, filename="zero.pdf")
    assert doc_zp is None
    assert val_zp.is_valid is False
    assert val_zp.rejection_code == "PDF_EMPTY_NO_PAGES"


def test_corrupted_and_disguised_files_rejected():
    doc_exe, val_exe = read_pdf_bytes(b"MZ\x90\x00not a pdf", filename="evil.pdf", content_type="application/pdf")
    assert doc_exe is None
    assert val_exe.rejection_code == "PDF_INVALID_HEADER"

    doc_ext, val_ext = read_pdf_bytes(b"%PDF-1.4...", filename="notpdf.txt", content_type="application/pdf")
    assert doc_ext is None
    assert val_ext.rejection_code == "PDF_INVALID_EXTENSION_OR_MIME"

    doc_mime, val_mime = read_pdf_bytes(b"%PDF-1.4...", filename="ok.pdf", content_type="text/html")
    assert doc_mime is None
    assert val_mime.rejection_code == "PDF_INVALID_EXTENSION_OR_MIME"

    doc_corrupt, val_corrupt = read_pdf_bytes(b"%PDF-1.4\ncorrupt garbage bytes %%\x00\xff", filename="bad.pdf")
    assert doc_corrupt is None
    assert val_corrupt.is_valid is False
    assert val_corrupt.rejection_code == "PDF_CORRUPTED"


def test_genuinely_rc4_encrypted_pdf_rejected():
    enc_pdf = build_rc4_encrypted_pdf(
        ["TAX INVOICE", "Invoice No: SECRET-1", "Grand total (INR) 100.00"],
        user_password="my-secret-pdf-password",
    )
    doc, val = read_pdf_bytes(enc_pdf, filename="protected.pdf")
    assert doc is None
    assert val.is_valid is False
    assert val.rejection_code == "PDF_PASSWORD_PROTECTED"


def test_scanned_image_only_pdf_rejected_with_clear_reason():
    scanned = build_scanned_image_only_pdf()
    doc, val = read_pdf_bytes(scanned, filename="scanned.pdf")
    assert doc is None
    assert val.is_valid is False
    assert val.rejection_code == "PDF_SCANNED_IMAGE_ONLY"
    assert val.is_scanned_image_only is True
    assert "unsupported in v1" in (val.rejection_reason or "").lower()


def test_oversized_and_excess_page_count_rejected():
    cfg = Settings(MAX_UPLOAD_SIZE_MB=1, MAX_PDF_PAGES=2, MAX_PDF_TEXT_CHARS=50_000)

    small_valid = build_text_pdf([["Page 1"], ["Page 2"], ["Page 3"]])
    doc_pages, val_pages = read_pdf_bytes(small_valid, filename="3pages.pdf", settings=cfg)
    assert doc_pages is None
    assert val_pages.rejection_code == "PDF_PAGE_LIMIT_EXCEEDED"

    oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 32))
    doc_size, val_size = read_pdf_bytes(oversized, filename="huge.pdf", settings=cfg)
    assert doc_size is None
    assert val_size.rejection_code == "PDF_TOO_LARGE"


def test_literal_js_text_and_metadata_not_falsely_rejected():
    benign_pdf = build_text_pdf(
        [["TAX INVOICE", "Item: /JS Library Support & /OpenAction Manual", "Total 100.00"]],
        info_entries={"Title": "Invoice referencing /JS and /OpenAction literal string"},
    )
    doc, val = read_pdf_bytes(benign_pdf, filename="benign_text.pdf")
    assert val.is_valid is True
    assert doc is not None
    assert "/JS Library Support" in doc.pages[0].normalized_text


def test_structural_actions_and_objstm_javascript_rejected():
    # 1. Catalog /OpenAction
    js_pdf = build_text_pdf(
        [["TAX INVOICE", "Invoice No: JS-1"]],
        extra_catalog_entries="/OpenAction << /S /JavaScript /JS (app.alert('xss')) >>",
    )
    doc_js, val_js = read_pdf_bytes(js_pdf, filename="evil_js.pdf")
    assert doc_js is None
    assert val_js.rejection_code == "PDF_UNSAFE_STRUCTURE"

    # 2. Indirect page annotation referencing /A << /S /Launch ... >>
    annot_pdf = build_text_pdf(
        [["TAX INVOICE", "Invoice No: ANNOT-1"]],
        page_extra_entries={0: "/Annots [6 0 R]"},
        extra_objects=[b"<< /Type /Annot /Subtype /Link /Rect [0 0 100 100] /A << /S /Launch /F (cmd.exe) >> >>"],
    )
    doc_annot, val_annot = read_pdf_bytes(annot_pdf, filename="evil_annot.pdf")
    assert doc_annot is None
    assert val_annot.rejection_code == "PDF_UNSAFE_STRUCTURE"

    # 3. Compressed PDF 1.5+ /ObjStm hiding /S /JavaScript
    objstm_pdf = build_objstm_pdf(b"<< /S /JavaScript /JS (app.alert(1)) >>")
    doc_stm, val_stm = read_pdf_bytes(objstm_pdf, filename="evil_objstm.pdf")
    assert doc_stm is None
    assert val_stm.rejection_code == "PDF_UNSAFE_STRUCTURE"


def test_decompression_bombs_flate_and_ascii85_chain_rejected():
    bomb_pdf = build_bomb_stream_pdf(uncompressed_bytes=9_000_000)
    doc_bomb, val_bomb = read_pdf_bytes(bomb_pdf, filename="bomb.pdf")
    assert doc_bomb is None
    assert val_bomb.rejection_code == "PDF_DECOMPRESSION_BOMB"

    chain_bomb = build_bomb_stream_pdf(uncompressed_bytes=9_000_000, ascii85_chain=True)
    doc_chain, val_chain = read_pdf_bytes(chain_bomb, filename="chain_bomb.pdf")
    assert doc_chain is None
    assert val_chain.rejection_code == "PDF_DECOMPRESSION_BOMB"


def test_pdf_parse_timeout_terminates_spawned_child_process():
    valid_pdf = build_text_pdf([["TAX INVOICE", "Invoice No: T-1", "Total 10.00"]])
    cfg = Settings(MAX_PDF_PARSE_SECONDS=0.35, PDF_TERMINATE_GRACE_SECONDS=0.5)
    spawned_pids: list[int] = []

    started = time.monotonic()
    doc, val = read_pdf_bytes(
        valid_pdf,
        filename="slow.pdf",
        settings=cfg,
        _worker_target=blocked_pdf_worker,
        _on_child_started=spawned_pids.append,
    )
    elapsed = time.monotonic() - started

    assert doc is None
    assert val.is_valid is False
    assert val.rejection_code == "PDF_PARSE_TIMEOUT"
    assert elapsed < 3.0
    assert len(spawned_pids) == 1
    assert not _is_os_process_alive(spawned_pids[0])


def test_pdf_worker_crash_cleans_up_child_and_returns_corrupted():
    valid_pdf = build_text_pdf([["TAX INVOICE", "Invoice No: T-2", "Total 20.00"]])
    spawned_pids: list[int] = []

    doc, val = read_pdf_bytes(
        valid_pdf,
        filename="crash.pdf",
        settings=Settings(MAX_PDF_PARSE_SECONDS=5.0),
        _worker_target=crashing_pdf_worker,
        _on_child_started=spawned_pids.append,
    )

    assert doc is None
    assert val.is_valid is False
    assert val.rejection_code == "PDF_CORRUPTED"
    assert len(spawned_pids) == 1
    assert not _is_os_process_alive(spawned_pids[0])


def test_unreliable_garbled_layout_routes_to_needs_review():
    garbled_pdf = build_text_pdf(
        [["(cid:12)(cid:13)(cid:14)(cid:15)(cid:16)(cid:17) TAX INVOICE", "Garbled total 123.00"]]
    )
    doc, val = read_pdf_bytes(garbled_pdf, filename="garbled.pdf")
    assert doc is not None
    assert val.is_valid is True
    assert val.layout_reliable is False
    assert val.needs_review is True
    assert val.review_reasons
