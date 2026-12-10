"""Safe text, word, and table extraction from text-based PDFs via spawn-isolated pdfplumber."""

from __future__ import annotations

import io
import json
import multiprocessing
import re
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Optional

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
from pdfminer.pdfparser import PDFSyntaxError
from pdfminer.psparser import PSException
from pdfplumber.utils.exceptions import PdfminerException

from app.core.config import Settings, get_settings
from app.core.security import sha256_hex
from app.extraction.pdf_validator import (
    evaluate_extracted_pages,
    inspect_pdf_document_structure,
    precheck_pdf_bytes,
)
from app.schemas.extraction import (
    PdfDocumentContent,
    PdfPageContent,
    PdfValidationResult,
    PdfWordToken,
)

CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
BACKEND_ROOT = Path(__file__).resolve().parents[2]


def sanitize_pdf_text(text: str) -> str:
    """Normalize Unicode compatibility forms and strip unsafe control bytes while keeping lines."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    normalized = CONTROL_CHAR_RE.sub("", normalized)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in normalized.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _extract_tables_safely(page: pdfplumber.page.Page) -> tuple[tuple[tuple[str, ...], ...], ...]:
    """Extract cell matrices from a pdfplumber page cleanly, returning normalized strings."""
    try:
        raw_tables = page.extract_tables() or []
    except Exception:
        return ()
    cleaned_tables: list[tuple[tuple[str, ...], ...]] = []
    for table in raw_tables:
        rows: list[tuple[str, ...]] = []
        for row in table:
            if not row:
                continue
            cleaned_row = tuple(sanitize_pdf_text(cell or "") for cell in row)
            if any(cleaned_row):
                rows.append(cleaned_row)
        if rows:
            cleaned_tables.append(tuple(rows))
    return tuple(cleaned_tables)


def _extract_pages_sync(
    raw_bytes: bytes,
    *,
    cfg: Settings,
    deadline: float,
) -> tuple[Optional[tuple[PdfPageContent, ...]], Optional[PdfValidationResult]]:
    """Run pdfplumber parsing and structural inspection with per-stage deadline checks."""
    size_bytes = len(raw_bytes)
    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            doc = getattr(pdf, "doc", None)
            if doc is not None:
                if getattr(doc, "encryption", None) is not None or not getattr(doc, "is_extractable", True):
                    return None, PdfValidationResult(
                        is_valid=False,
                        rejection_code="PDF_PASSWORD_PROTECTED",
                        rejection_reason="Password-protected or encrypted PDFs cannot be processed.",
                        file_size_bytes=size_bytes,
                        layout_reliable=False,
                    )

            total_pages = len(pdf.pages)
            if total_pages == 0:
                return None, PdfValidationResult(
                    is_valid=False,
                    rejection_code="PDF_EMPTY_NO_PAGES",
                    rejection_reason="PDF contains 0 pages.",
                    file_size_bytes=size_bytes,
                    layout_reliable=False,
                )
            if total_pages > cfg.MAX_PDF_PAGES:
                return None, PdfValidationResult(
                    is_valid=False,
                    rejection_code="PDF_PAGE_LIMIT_EXCEEDED",
                    rejection_reason=f"PDF has {total_pages} pages, exceeding limit {cfg.MAX_PDF_PAGES}.",
                    file_size_bytes=size_bytes,
                    page_count=total_pages,
                    layout_reliable=False,
                )

            if doc is not None:
                unsafe_reason = inspect_pdf_document_structure(doc, pdf.pages)
                if unsafe_reason is not None:
                    return None, PdfValidationResult(
                        is_valid=False,
                        rejection_code="PDF_UNSAFE_STRUCTURE",
                        rejection_reason=unsafe_reason,
                        file_size_bytes=size_bytes,
                        page_count=total_pages,
                        layout_reliable=False,
                    )

            pages: list[PdfPageContent] = []
            running_chars = 0
            for idx, page in enumerate(pdf.pages, start=1):
                if time.monotonic() > deadline:
                    return None, PdfValidationResult(
                        is_valid=False,
                        rejection_code="PDF_PARSE_TIMEOUT",
                        rejection_reason=f"PDF parsing exceeded time budget ({cfg.MAX_PDF_PARSE_SECONDS}s).",
                        file_size_bytes=size_bytes,
                        page_count=total_pages,
                        layout_reliable=False,
                    )

                raw_text = page.extract_text() or ""
                running_chars += len(raw_text)
                if running_chars > cfg.MAX_PDF_TEXT_CHARS:
                    return None, PdfValidationResult(
                        is_valid=False,
                        rejection_code="PDF_DECOMPRESSION_BOMB",
                        rejection_reason=(
                            f"Cumulative extracted text exceeded {cfg.MAX_PDF_TEXT_CHARS} characters."
                        ),
                        file_size_bytes=size_bytes,
                        page_count=total_pages,
                        total_text_chars=running_chars,
                        layout_reliable=False,
                    )

                raw_words = page.extract_words() or []
                words = tuple(
                    PdfWordToken(
                        text=sanitize_pdf_text(str(w.get("text", ""))),
                        x0=float(w.get("x0", 0.0)),
                        top=float(w.get("top", 0.0)),
                        x1=float(w.get("x1", 0.0)),
                        bottom=float(w.get("bottom", 0.0)),
                    )
                    for w in raw_words
                    if sanitize_pdf_text(str(w.get("text", "")))
                )
                tables = _extract_tables_safely(page)
                normalized_text = sanitize_pdf_text(raw_text)
                pages.append(
                    PdfPageContent(
                        page_number=idx,
                        raw_text=raw_text,
                        normalized_text=normalized_text,
                        tables=tables,
                        words=words,
                        image_count=len(getattr(page, "images", ()) or ()),
                        char_count=len(normalized_text),
                    )
                )
            return tuple(pages), None

    except (PDFPasswordIncorrect, PDFEncryptionError):
        return None, PdfValidationResult(
            is_valid=False,
            rejection_code="PDF_PASSWORD_PROTECTED",
            rejection_reason="Password-protected or encrypted PDFs are rejected.",
            file_size_bytes=size_bytes,
            layout_reliable=False,
        )
    except PdfminerException as exc:
        inner = exc.args[0] if exc.args else exc.__cause__
        if (
            isinstance(inner, (PDFPasswordIncorrect, PDFEncryptionError))
            or "password" in str(exc).lower()
            or "encrypt" in str(exc).lower()
        ):
            return None, PdfValidationResult(
                is_valid=False,
                rejection_code="PDF_PASSWORD_PROTECTED",
                rejection_reason="Password-protected or encrypted PDFs are rejected.",
                file_size_bytes=size_bytes,
                layout_reliable=False,
            )
        return None, PdfValidationResult(
            is_valid=False,
            rejection_code="PDF_CORRUPTED",
            rejection_reason=f"PDF file could not be parsed cleanly ({type(inner).__name__ if inner else type(exc).__name__}).",
            file_size_bytes=size_bytes,
            layout_reliable=False,
        )
    except (PDFSyntaxError, PSException, ValueError, TypeError, KeyError, OSError, MemoryError) as exc:
        return None, PdfValidationResult(
            is_valid=False,
            rejection_code="PDF_CORRUPTED",
            rejection_reason=f"PDF file could not be parsed cleanly ({type(exc).__name__}).",
            file_size_bytes=size_bytes,
            layout_reliable=False,
        )


def _pdf_worker_entrypoint(
    raw_bytes: bytes,
    worker_cfg_dict: dict[str, Any],
    result_path: str,
    backend_dir: str,
    deadline_monotonic: float,
) -> None:
    """Spawn-safe top-level child process entrypoint for PDF validation and text extraction."""
    if backend_dir and backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    size_bytes = len(raw_bytes)
    try:
        # Reconstruct non-secret Settings subset cleanly without reading .env secrets
        cfg = Settings(_env_file=None, **worker_cfg_dict)
        page_tuple, early_rejection = _extract_pages_sync(
            raw_bytes,
            cfg=cfg,
            deadline=deadline_monotonic,
        )
        payload = {
            "pages": [p.model_dump(mode="json") for p in page_tuple] if page_tuple is not None else None,
            "rejection": early_rejection.model_dump(mode="json") if early_rejection is not None else None,
        }
    except BaseException as exc:
        payload = {
            "pages": None,
            "rejection": PdfValidationResult(
                is_valid=False,
                rejection_code="PDF_CORRUPTED",
                rejection_reason=f"PDF worker failed unexpectedly ({type(exc).__name__}).",
                file_size_bytes=size_bytes,
                layout_reliable=False,
            ).model_dump(mode="json"),
        }

    Path(result_path).write_text(json.dumps(payload), encoding="utf-8")


def _worker_settings_dict(cfg: Settings) -> dict[str, Any]:
    """Build minimal non-secret Settings dict for the untrusted-PDF child process."""
    return {
        "APP_ENV": "test" if cfg.APP_ENV == "test" else "local",
        "MAX_UPLOAD_SIZE_MB": cfg.MAX_UPLOAD_SIZE_MB,
        "MAX_PDF_PAGES": cfg.MAX_PDF_PAGES,
        "MAX_PDF_TEXT_CHARS": cfg.MAX_PDF_TEXT_CHARS,
        "MAX_PDF_PARSE_SECONDS": cfg.MAX_PDF_PARSE_SECONDS,
        "PDF_TERMINATE_GRACE_SECONDS": cfg.PDF_TERMINATE_GRACE_SECONDS,
    }


def read_pdf_bytes(
    raw_bytes: bytes,
    *,
    filename: Optional[str] = None,
    content_type: Optional[str] = None,
    settings: Optional[Settings] = None,
    _worker_target: Optional[Callable[..., None]] = None,
    _on_child_started: Optional[Callable[[int], None]] = None,
) -> tuple[Optional[PdfDocumentContent], PdfValidationResult]:
    """Validate and extract all pages of a PDF inside a spawn-isolated worker process.

    Guarantees bounded wall-clock execution on Windows and POSIX: if the child process
    exceeds MAX_PDF_PARSE_SECONDS, Process.terminate() (escalating to Process.kill()
    if needed) terminates the OS worker process before returning PDF_PARSE_TIMEOUT.
    """
    cfg = settings or get_settings()
    precheck_failure = precheck_pdf_bytes(
        raw_bytes,
        filename=filename,
        content_type=content_type,
        settings=cfg,
    )
    if precheck_failure is not None:
        return None, precheck_failure

    size_bytes = len(raw_bytes)
    file_sha256 = sha256_hex(raw_bytes)
    timeout_secs = max(0.05, float(cfg.MAX_PDF_PARSE_SECONDS))
    grace_secs = max(0.2, float(cfg.PDF_TERMINATE_GRACE_SECONDS))
    worker_cfg = _worker_settings_dict(cfg)
    target_fn = _worker_target or _pdf_worker_entrypoint

    ctx = multiprocessing.get_context("spawn")
    proc = None

    with tempfile.TemporaryDirectory(prefix="pdf_extract_") as tmp_dir:
        result_path = str(Path(tmp_dir) / "result.json")
        deadline = time.monotonic() + timeout_secs
        proc = ctx.Process(
            target=target_fn,
            args=(raw_bytes, worker_cfg, result_path, str(BACKEND_ROOT), deadline),
            daemon=False,
        )
        try:
            proc.start()
            if proc.pid is not None and _on_child_started is not None:
                _on_child_started(proc.pid)

            proc.join(timeout=timeout_secs)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=grace_secs)
                if proc.is_alive():
                    proc.kill()
                    proc.join(timeout=grace_secs)
                return None, PdfValidationResult(
                    is_valid=False,
                    rejection_code="PDF_PARSE_TIMEOUT",
                    rejection_reason=f"PDF parsing exceeded time budget ({cfg.MAX_PDF_PARSE_SECONDS}s).",
                    file_size_bytes=size_bytes,
                    layout_reliable=False,
                )

            result_file = Path(result_path)
            if not result_file.exists():
                return None, PdfValidationResult(
                    is_valid=False,
                    rejection_code="PDF_CORRUPTED",
                    rejection_reason=f"PDF worker exited unexpectedly (exitcode={proc.exitcode}).",
                    file_size_bytes=size_bytes,
                    layout_reliable=False,
                )

            data = json.loads(result_file.read_text(encoding="utf-8"))
            if data.get("rejection") is not None:
                rejection = PdfValidationResult.model_validate(data["rejection"])
                return None, rejection

            raw_pages = data.get("pages")
            if raw_pages is None:
                return None, PdfValidationResult(
                    is_valid=False,
                    rejection_code="PDF_CORRUPTED",
                    rejection_reason="PDF worker produced neither pages nor rejection details.",
                    file_size_bytes=size_bytes,
                    layout_reliable=False,
                )
            page_tuple = tuple(PdfPageContent.model_validate(p) for p in raw_pages)
        except Exception as exc:
            return None, PdfValidationResult(
                is_valid=False,
                rejection_code="PDF_CORRUPTED",
                rejection_reason=f"Failed to read parsed PDF worker output ({type(exc).__name__}).",
                file_size_bytes=size_bytes,
                layout_reliable=False,
            )
        finally:
            if proc is not None:
                try:
                    if proc.is_alive():
                        proc.kill()
                        proc.join(timeout=1.0)
                finally:
                    try:
                        proc.close()
                    except ValueError:
                        pass

    validation = evaluate_extracted_pages(page_tuple, file_size_bytes=size_bytes, settings=cfg)
    if not validation.is_valid:
        return None, validation

    return (
        PdfDocumentContent(
            file_sha256=file_sha256,
            page_count=len(page_tuple),
            pages=page_tuple,
            validation=validation,
        ),
        validation,
    )
