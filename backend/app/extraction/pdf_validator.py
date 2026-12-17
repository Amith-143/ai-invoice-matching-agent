"""Pre-extraction and structural PDF safety, encryption, scanned-image, and layout validation."""

from __future__ import annotations

import base64
import re
import zlib
from typing import Any, Optional

from pdfminer.pdftypes import PDFObjRef, PDFStream, resolve1
from pdfminer.psparser import PSLiteral

from app.core.config import Settings, get_settings
from app.schemas.extraction import PdfPageContent, PdfRejectionCode, PdfValidationResult

PDF_MAGIC_PREFIX = b"%PDF-"
MAX_RAW_STREAM_EXPANSION_RATIO = 120
MAX_INSPECTED_PDF_OBJECTS = 2500
MIN_EXTRACTABLE_TEXT_CHARS = 15
CID_ARTIFACT_PATTERN = re.compile(r"\(cid:\d+\)")

UNSAFE_ACTIVE_DICT_KEYS = frozenset(
    {
        "JavaScript",
        "JS",
        "OpenAction",
        "AA",
        "Launch",
        "RichMedia",
        "SubmitForm",
        "ImportData",
    }
)
UNSAFE_ACTIVE_ACTION_TYPES = frozenset(
    {"JavaScript", "JS", "Launch", "SubmitForm", "ImportData", "RichMedia"}
)
UNSAFE_ATTACHMENT_TYPES = frozenset({"EmbeddedFile", "Filespec"})
UNSAFE_ANNOTATION_SUBTYPES = frozenset({"FileAttachment"})
UNSAFE_DICT_KEYS = UNSAFE_ACTIVE_DICT_KEYS | frozenset({"EmbeddedFile", "EmbeddedFiles", "EF", "AF"})

ATTACHMENT_REJECTION_MESSAGE = (
    "This PDF contains an embedded attachment and cannot be uploaded. "
    "Please remove the attachment and upload the invoice again."
)
ACTIVE_CONTENT_REJECTION_MESSAGE = (
    "This PDF contains unsupported active content or actions and cannot be uploaded for security reasons."
)
STREAM_WITH_DICT_PATTERN = re.compile(
    rb"<<(?P<dict>(?:(?!>>\s*stream).)*)>>\s*stream\r?\n(?P<body>.*?)\r?\nendstream",
    re.DOTALL,
)
FILTER_NAME_RE = re.compile(rb"/([A-Za-z0-9]+)")


def _reject(
    code: PdfRejectionCode,
    reason: str,
    *,
    file_size_bytes: int = 0,
    page_count: int = 0,
    total_text_chars: int = 0,
    total_words: int = 0,
    total_images: int = 0,
    is_scanned: bool = False,
) -> PdfValidationResult:
    return PdfValidationResult(
        is_valid=False,
        rejection_code=code,
        rejection_reason=reason,
        needs_review=False,
        file_size_bytes=file_size_bytes,
        page_count=page_count,
        total_text_chars=total_text_chars,
        total_words=total_words,
        total_images=total_images,
        is_scanned_image_only=is_scanned,
        layout_reliable=False,
    )


def _extract_stream_filters(dict_bytes: bytes) -> list[str]:
    """Parse /Filter single name or array from raw stream dictionary bytes."""
    m = re.search(rb"/Filter\s*(\[[^\]]*\]|/[A-Za-z0-9]+)", dict_bytes, re.DOTALL)
    if not m:
        return []
    return [tok.decode("ascii", errors="ignore") for tok in FILTER_NAME_RE.findall(m.group(1))]


def _decode_supported_stream(body: bytes, filters: list[str], max_bytes: int) -> Optional[bytes]:
    """Decode only supported pre-check stream filters cleanly.

    Explicitly supports ASCIIHexDecode, ASCII85Decode, and FlateDecode chains.
    Returns None when a stream uses an unsupported filter (e.g. LZWDecode/JBIG2Decode)
    or when malformed encoding fails cleanly (later handled by pdfplumber).
    """
    current = body
    if not filters and body and body[0] == 0x78:
        # Fallback for raw zlib streams missing explicit /Filter metadata in synthetic fixtures
        filters = ["FlateDecode"]
    if not filters:
        return None

    supported = {"ASCIIHexDecode", "AHx", "ASCII85Decode", "A85", "FlateDecode", "Fl"}
    if any(f not in supported for f in filters):
        return None

    for flt in filters:
        if flt in {"ASCIIHexDecode", "AHx"}:
            hex_clean = re.sub(rb"\s+", b"", current).rstrip(b">")
            if len(hex_clean) > max_bytes * 2 + 4:
                return b"\x00" * (max_bytes + 1)
            try:
                current = bytes.fromhex(hex_clean.decode("ascii"))
            except ValueError:
                return None
        elif flt in {"ASCII85Decode", "A85"}:
            if len(current) > max_bytes * 2 + 16:
                return b"\x00" * (max_bytes + 1)
            try:
                trimmed = current.strip()
                if trimmed.endswith(b"~>"):
                    trimmed = trimmed[:-2]
                current = base64.a85decode(trimmed, adobe=False)
            except Exception:
                return None
        elif flt in {"FlateDecode", "Fl"}:
            try:
                decomp = zlib.decompressobj()
                current = decomp.decompress(current, max_bytes + 1)
            except zlib.error:
                return None
        if len(current) > max_bytes:
            return current
    return current


def _has_decompression_bomb(raw_bytes: bytes, max_text_chars: int) -> Optional[str]:
    """Inspect supported compressed stream filters safely without exhausting memory.

    Supports FlateDecode, ASCII85Decode, and ASCIIHexDecode chains. Streams using
    other filters (e.g. LZWDecode, DCTDecode) are bounded by upload size, page limits,
    and cumulative extracted text checks during pdfplumber parsing.
    """
    max_expanded_bytes = max(max_text_chars * 8, 8 * 1024 * 1024)
    total_expanded = 0
    for match in STREAM_WITH_DICT_PATTERN.finditer(raw_bytes):
        dict_bytes = match.group("dict")
        compressed = match.group("body")
        if not compressed:
            continue
        filters = _extract_stream_filters(dict_bytes)
        decoded = _decode_supported_stream(compressed, filters, max_expanded_bytes)
        if decoded is None:
            continue
        expanded_len = len(decoded)
        total_expanded += expanded_len
        if expanded_len > max_expanded_bytes or total_expanded > max_expanded_bytes * 2:
            return "PDF stream expansion exceeds safe memory limits (suspected decompression bomb)."
        if (
            len(compressed) > 1024
            and expanded_len / len(compressed) > MAX_RAW_STREAM_EXPANSION_RATIO
            and expanded_len > 1_000_000
        ):
            return "PDF stream compression ratio exceeds safe limits."
    return None


def precheck_pdf_bytes(
    raw_bytes: bytes,
    *,
    filename: Optional[str] = None,
    content_type: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Optional[PdfValidationResult]:
    """Run byte-level safety & limit checks before invoking pdfplumber."""
    cfg = settings or get_settings()
    size_bytes = len(raw_bytes)

    if size_bytes == 0:
        return _reject("PDF_EMPTY_FILE", "Uploaded PDF file is empty (0 bytes).", file_size_bytes=0)

    max_bytes = cfg.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if size_bytes > max_bytes:
        return _reject(
            "PDF_TOO_LARGE",
            f"PDF size ({size_bytes} bytes) exceeds maximum allowed {cfg.MAX_UPLOAD_SIZE_MB} MB.",
            file_size_bytes=size_bytes,
        )

    if filename is not None and not filename.strip().lower().endswith(".pdf"):
        return _reject(
            "PDF_INVALID_EXTENSION_OR_MIME",
            "Uploaded file must have a .pdf extension.",
            file_size_bytes=size_bytes,
        )

    if content_type is not None:
        normalized_mime = content_type.split(";")[0].strip().lower()
        if normalized_mime not in {"application/pdf", "application/x-pdf", "application/octet-stream"}:
            return _reject(
                "PDF_INVALID_EXTENSION_OR_MIME",
                f"Unsupported MIME type {normalized_mime!r}; expected application/pdf.",
                file_size_bytes=size_bytes,
            )

    header_window = raw_bytes[:1024].lstrip(b"\xef\xbb\xbf\r\n\t ")
    if not header_window.startswith(PDF_MAGIC_PREFIX):
        return _reject(
            "PDF_INVALID_HEADER",
            "File header does not start with a valid %PDF- signature.",
            file_size_bytes=size_bytes,
        )

    bomb_reason = _has_decompression_bomb(raw_bytes, cfg.MAX_PDF_TEXT_CHARS)
    if bomb_reason is not None:
        return _reject(
            "PDF_DECOMPRESSION_BOMB",
            bomb_reason,
            file_size_bytes=size_bytes,
        )

    return None


def _literal_name(value: Any) -> Optional[str]:
    if isinstance(value, PSLiteral):
        return str(value.name).lstrip("/")
    if isinstance(value, str):
        return value.lstrip("/")
    return None


def _resolve_safe(value: Any) -> Any:
    if isinstance(value, PDFObjRef):
        try:
            return resolve1(value)
        except Exception:
            return None
    return value


def _name_tree_has_entries(
    tree_obj: Any,
    *,
    visited_objids: set[int],
    depth: int = 0,
) -> bool:
    if depth > 6:
        return True
    if isinstance(tree_obj, PDFObjRef):
        if tree_obj.objid in visited_objids:
            return False
        visited_objids.add(tree_obj.objid)
    resolved = _resolve_safe(tree_obj)
    if resolved is None:
        return False
    if not isinstance(resolved, dict):
        return bool(resolved)

    if "EF" in resolved or _literal_name(resolved.get("Type")) in UNSAFE_ATTACHMENT_TYPES:
        return True
    if "Names" in resolved:
        names_val = _resolve_safe(resolved["Names"])
        if isinstance(names_val, list) and len(names_val) > 0:
            return True
    if "Kids" in resolved:
        kids_val = _resolve_safe(resolved["Kids"])
        if isinstance(kids_val, list):
            for kid in kids_val[:100]:
                if _name_tree_has_entries(kid, visited_objids=visited_objids, depth=depth + 1):
                    return True
    return False


def _has_non_empty_attachment_value(value: Any) -> bool:
    resolved = _resolve_safe(value)
    if isinstance(resolved, PDFStream):
        return True
    if isinstance(resolved, list):
        return len(resolved) > 0
    if isinstance(resolved, dict):
        return len(resolved) > 0
    return False


def _dict_has_unsafe_structure(
    obj: Any,
    *,
    visited_objids: set[int],
    depth: int = 0,
    max_depth: int = 8,
) -> Optional[str]:
    """Recursively inspect PDF object dictionaries & stream attrs while avoiding text/prose scans."""
    if depth > max_depth or len(visited_objids) > MAX_INSPECTED_PDF_OBJECTS:
        return None

    if isinstance(obj, PDFObjRef):
        if obj.objid in visited_objids:
            return None
        visited_objids.add(obj.objid)
        try:
            obj = resolve1(obj)
        except Exception:
            return None

    if isinstance(obj, PDFStream):
        return _dict_has_unsafe_structure(
            getattr(obj, "attrs", None),
            visited_objids=visited_objids,
            depth=depth + 1,
            max_depth=max_depth,
        )

    if isinstance(obj, list):
        for item in obj[:200]:
            hit = _dict_has_unsafe_structure(
                item,
                visited_objids=visited_objids,
                depth=depth + 1,
                max_depth=max_depth,
            )
            if hit:
                return hit
        return None

    if not isinstance(obj, dict):
        return None

    for k, v in obj.items():
        key_name = _literal_name(k) or str(k).lstrip("/")
        if key_name in UNSAFE_ACTIVE_DICT_KEYS:
            return ACTIVE_CONTENT_REJECTION_MESSAGE
        if key_name == "Type":
            lit = _literal_name(v)
            if lit in UNSAFE_ATTACHMENT_TYPES:
                return ATTACHMENT_REJECTION_MESSAGE
        if key_name in {"S", "Subtype"}:
            lit = _literal_name(v)
            if lit in UNSAFE_ACTIVE_ACTION_TYPES:
                return ACTIVE_CONTENT_REJECTION_MESSAGE
            if lit in UNSAFE_ANNOTATION_SUBTYPES:
                return ATTACHMENT_REJECTION_MESSAGE
        if key_name in {"EmbeddedFile", "EF", "AF"} and _has_non_empty_attachment_value(v):
            return ATTACHMENT_REJECTION_MESSAGE
        if key_name == "EmbeddedFiles" and _name_tree_has_entries(
            v, visited_objids=set(visited_objids)
        ):
            return ATTACHMENT_REJECTION_MESSAGE

    # Dereference action- and attachment-bearing containers cleanly
    for branch_key in (
        "Names",
        "AcroForm",
        "Fields",
        "Annots",
        "A",
        "FS",
        "OpenAction",
        "AA",
        "EF",
        "AF",
        "EmbeddedFiles",
        "JavaScript",
        "Kids",
    ):
        if branch_key in obj:
            hit = _dict_has_unsafe_structure(
                obj[branch_key],
                visited_objids=visited_objids,
                depth=depth + 1,
                max_depth=max_depth,
            )
            if hit:
                return hit

    return None


def inspect_pdf_document_structure(doc: Any, pages: Optional[list[Any]] = None) -> Optional[str]:
    """Structurally inspect catalog, pages, annotations, forms, and xref objects (including /ObjStm).

    Never scans plain text strings or page prose bytes as active tokens, avoiding false positives
    when document text or metadata mentions strings like '/JS' or '/OpenAction'.
    """
    if doc is None:
        return None

    visited: set[int] = set()
    catalog_hit = _dict_has_unsafe_structure(getattr(doc, "catalog", None), visited_objids=visited)
    if catalog_hit:
        return catalog_hit

    if pages:
        for page in pages:
            page_dict = getattr(page, "page_obj", None)
            if page_dict is not None:
                hit = _dict_has_unsafe_structure(page_dict, visited_objids=visited)
                if hit:
                    return hit

    # Also traverse xref indirect objects (resolving PDF 1.5+ /ObjStm compressed objects)
    xrefs = getattr(doc, "xrefs", None) or ()
    seen_xref_ids = 0
    for xref in xrefs:
        get_objids = getattr(xref, "get_objids", None)
        if not callable(get_objids):
            continue
        for objid in get_objids():
            seen_xref_ids += 1
            if seen_xref_ids > MAX_INSPECTED_PDF_OBJECTS:
                break
            if objid in visited:
                continue
            visited.add(objid)
            try:
                resolved = doc.getobj(objid)
            except Exception:
                continue
            if isinstance(resolved, (dict, PDFStream)):
                hit = _dict_has_unsafe_structure(resolved, visited_objids=visited, depth=1)
                if hit:
                    return hit

    return None


def catalog_has_unsafe_keys(catalog: object) -> bool:
    """Inspect parsed PDF catalog keys cleanly (kept for direct unit tests/callers)."""
    return _dict_has_unsafe_structure(catalog, visited_objids=set()) is not None


def evaluate_extracted_pages(
    pages: tuple[PdfPageContent, ...],
    *,
    file_size_bytes: int,
    settings: Optional[Settings] = None,
) -> PdfValidationResult:
    """Validate page count, extractable text vs scanned-image detection, and layout reliability."""
    cfg = settings or get_settings()
    page_count = len(pages)
    if page_count == 0:
        return _reject("PDF_EMPTY_NO_PAGES", "PDF contains 0 pages.", file_size_bytes=file_size_bytes)

    if page_count > cfg.MAX_PDF_PAGES:
        return _reject(
            "PDF_PAGE_LIMIT_EXCEEDED",
            f"PDF has {page_count} pages, exceeding the limit of {cfg.MAX_PDF_PAGES} pages.",
            file_size_bytes=file_size_bytes,
            page_count=page_count,
        )

    combined_text = "\n".join(p.raw_text for p in pages)
    total_chars = len(combined_text)
    meaningful_chars = sum(1 for ch in combined_text if not ch.isspace())
    total_words = sum(len(p.words) for p in pages)
    total_images = sum(p.image_count for p in pages)

    if total_chars > cfg.MAX_PDF_TEXT_CHARS:
        return _reject(
            "PDF_DECOMPRESSION_BOMB",
            f"Extracted text length ({total_chars} chars) exceeds limit ({cfg.MAX_PDF_TEXT_CHARS}).",
            file_size_bytes=file_size_bytes,
            page_count=page_count,
            total_text_chars=total_chars,
            total_words=total_words,
            total_images=total_images,
        )

    if meaningful_chars < MIN_EXTRACTABLE_TEXT_CHARS:
        if total_images > 0:
            return _reject(
                "PDF_SCANNED_IMAGE_ONLY",
                "Scanned or image-only PDFs without extractable text are unsupported in v1.",
                file_size_bytes=file_size_bytes,
                page_count=page_count,
                total_text_chars=meaningful_chars,
                total_words=total_words,
                total_images=total_images,
                is_scanned=True,
            )
        return _reject(
            "PDF_NO_EXTRACTABLE_TEXT",
            "PDF contains no usable extractable text.",
            file_size_bytes=file_size_bytes,
            page_count=page_count,
            total_text_chars=meaningful_chars,
            total_words=total_words,
            total_images=total_images,
        )

    review_reasons: list[str] = []
    cid_hits = len(CID_ARTIFACT_PATTERN.findall(combined_text))
    replacement_hits = combined_text.count("\ufffd")
    if cid_hits >= 5 or replacement_hits >= 5:
        review_reasons.append(
            f"PDF text contains unmapped font glyphs or replacement characters (cid={cid_hits}, replacement={replacement_hits})."
        )

    non_empty_lines = [ln.strip() for ln in combined_text.splitlines() if ln.strip()]
    if len(non_empty_lines) >= 12:
        single_char_lines = sum(1 for ln in non_empty_lines if len(ln) == 1)
        if single_char_lines / len(non_empty_lines) > 0.65:
            review_reasons.append("PDF text appears severely fragmented across single-character lines.")

    if total_words < 5 and meaningful_chars >= MIN_EXTRACTABLE_TEXT_CHARS:
        review_reasons.append("PDF text word segmentation is abnormal.")

    layout_reliable = len(review_reasons) == 0
    return PdfValidationResult(
        is_valid=True,
        needs_review=not layout_reliable,
        review_reasons=tuple(review_reasons),
        file_size_bytes=file_size_bytes,
        page_count=page_count,
        total_text_chars=meaningful_chars,
        total_words=total_words,
        total_images=total_images,
        is_scanned_image_only=False,
        layout_reliable=layout_reliable,
    )
