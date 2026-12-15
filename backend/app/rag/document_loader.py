"""Controlled document validation and page-aware text loading for Stage 8 RAG."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from app.core.config import Settings
from app.core.security import sha256_hex
from app.extraction.pdf_reader import read_pdf_bytes, sanitize_pdf_text
from app.rag.security import sanitize_filename, validate_document_identifier
from app.schemas.rag import (
    DocumentClassification,
    DocumentType,
    ExtractedPage,
    LoadedDocument,
    RagError,
    SourceKind,
)

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".md", ".txt"})
PAGE_MARKER_RE = re.compile(r"^\[\[\s*PAGE\s+(\d+)\s*\]\]\s*$", re.IGNORECASE)


def _extract_text_pages(raw_bytes: bytes) -> tuple[ExtractedPage, ...]:
    """Decode UTF-8 policy text/Markdown cleanly and preserve explicit [[PAGE N]] page markers."""
    if b"\x00" in raw_bytes:
        raise RagError(422, "UNSUPPORTED_DOCUMENT", "Binary/null bytes detected in text policy document.")
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RagError(422, "UNSUPPORTED_DOCUMENT", "Policy text document must be valid UTF-8.") from exc

    normalized_full = sanitize_pdf_text(decoded)
    if len(normalized_full) < 20:
        raise RagError(422, "EMPTY_DOCUMENT", "Document contains insufficient extractable text.")

    pages_map: dict[int, list[str]] = {}
    current_page = 1
    for line in normalized_full.splitlines():
        marker = PAGE_MARKER_RE.match(line.strip())
        if marker:
            current_page = max(1, int(marker.group(1)))
            pages_map.setdefault(current_page, [])
            continue
        pages_map.setdefault(current_page, []).append(line)

    pages = tuple(
        ExtractedPage(page_number=pnum, text="\n".join(lines).strip())
        for pnum, lines in sorted(pages_map.items())
        if "\n".join(lines).strip()
    )
    if not pages:
        raise RagError(422, "EMPTY_DOCUMENT", "No readable policy content remained after normalization.")
    return pages


def load_knowledge_document(
    *,
    raw_bytes: bytes,
    filename: str,
    document_id: str,
    document_type: DocumentType,
    version: str,
    source: str,
    source_kind: SourceKind,
    classification: DocumentClassification,
    settings: Settings,
    supplier_name: str | None = None,
) -> LoadedDocument:
    """Validate and parse PDF/Markdown/text knowledge documents while keeping source page references."""
    if not raw_bytes:
        raise RagError(422, "EMPTY_DOCUMENT", "Uploaded knowledge document is empty.")
    max_bytes = settings.RAG_MAX_DOC_SIZE_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise RagError(
            422,
            "DOCUMENT_TOO_LARGE",
            f"Knowledge document exceeds {settings.RAG_MAX_DOC_SIZE_MB} MB limit.",
        )

    clean_id, clean_ver = validate_document_identifier(document_id, version)
    clean_name = sanitize_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise RagError(
            422,
            "UNSUPPORTED_DOCUMENT_FORMAT",
            f"Unsupported extension '{ext}'. Allowed formats: .pdf, .md, .txt.",
        )

    file_sha = sha256_hex(raw_bytes)
    if ext == ".pdf":
        parsed_pdf, validation = read_pdf_bytes(raw_bytes, settings=settings)
        if parsed_pdf is None or not validation.is_valid:
            raise RagError(
                422,
                validation.rejection_code or "UNSUPPORTED_PDF",
                validation.rejection_reason or "PDF document failed structural/content safety validation.",
                details={"rejection_code": validation.rejection_code},
            )
        pages = tuple(
            ExtractedPage(page_number=p.page_number, text=(p.normalized_text or p.raw_text).strip())
            for p in parsed_pdf.pages
            if (p.normalized_text or p.raw_text).strip()
        )
        if not pages:
            raise RagError(422, "EMPTY_DOCUMENT", "Validated PDF yielded no non-empty text pages.")
        file_ext: Literal[".pdf", ".md", ".txt"] = ".pdf"
    else:
        pages = _extract_text_pages(raw_bytes)
        file_ext = ".md" if ext == ".md" else ".txt"

    clean_supplier = supplier_name.strip() if supplier_name and supplier_name.strip() else None
    return LoadedDocument(
        document_id=clean_id,
        filename=clean_name,
        file_ext=file_ext,
        document_type=document_type,
        version=clean_ver,
        source=source.strip() or clean_name,
        source_kind=source_kind,
        classification=classification,
        supplier_name=clean_supplier,
        file_sha256=file_sha,
        page_count=max(p.page_number for p in pages),
        pages=pages,
        raw_bytes=raw_bytes,
    )
