"""Structure-aware and page-aware hierarchical chunking for policy and contract documents."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import Settings
from app.core.security import sha256_hex
from app.schemas.rag import DocumentChunk, LoadedDocument

HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+.+|(?:Section|Clause|Article)\s+\d+(?:\.\d+)*\b.*|\d+(?:\.\d+)*\.\s+[A-Z].+)$"
)


@dataclass(frozen=True)
class _SectionBlock:
    section_heading: str
    page_number: int
    paragraphs: tuple[str, ...]


METADATA_BANNER_PREFIXES = (
    "[SYNTHETIC",
    "#",
    "Document ID:",
    "Classification:",
    "Owner:",
    "Supplier Name:",
    "Effective Window:",
)


def _is_preamble_or_tiny(paras: list[tuple[int, str]], min_chars: int) -> bool:
    if sum(len(p) for _, p in paras) < min_chars:
        return True
    for _, p in paras:
        for ln in p.splitlines():
            s = ln.strip()
            if s and not s.startswith(METADATA_BANNER_PREFIXES):
                return False
    return True


def _extract_page_sections(doc: LoadedDocument) -> list[_SectionBlock]:
    """Split each page cleanly along heading boundaries without losing page provenance."""
    blocks: list[_SectionBlock] = []
    active_heading = doc.document_id
    for page in doc.pages:
        current_lines: list[str] = []

        def _flush() -> None:
            nonlocal current_lines
            body = "\n".join(current_lines).strip()
            if body:
                paras = tuple(p.strip() for p in re.split(r"\n{2,}", body) if p.strip())
                if paras:
                    blocks.append(
                        _SectionBlock(
                            section_heading=active_heading,
                            page_number=page.page_number,
                            paragraphs=paras,
                        )
                    )
            current_lines = []

        for raw_line in page.text.splitlines():
            line = raw_line.strip()
            if not line:
                current_lines.append("")
                continue
            if HEADING_RE.match(line):
                _flush()
                active_heading = re.sub(r"^#{1,4}\s*", "", line).strip()[:180]
                current_lines.append(line)
            else:
                current_lines.append(line)
        _flush()
    return blocks


def _split_oversized_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """Split an unusually long paragraph at sentence boundaries only when exceeding max_chars."""
    if len(paragraph) <= max_chars:
        return [paragraph]
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)
    parts: list[str] = []
    current = ""
    for sent in sentences:
        if not current:
            current = sent
        elif len(current) + 1 + len(sent) <= max_chars:
            current = f"{current} {sent}"
        else:
            parts.append(current)
            current = sent
    if current:
        parts.append(current)
    return [p for p in parts if p]


def chunk_loaded_document(doc: LoadedDocument, *, settings: Settings) -> list[DocumentChunk]:
    """Create structure-aware, page-preserving chunks respecting section coherence."""
    blocks = _extract_page_sections(doc)
    max_chars = settings.RAG_CHUNK_MAX_CHARS
    overlap_paras = settings.RAG_CHUNK_OVERLAP_PARAGRAPHS

    chunks: list[DocumentChunk] = []
    idx = 0

    def _emit_chunk(heading: str, page_start: int, page_end: int, text: str) -> None:
        nonlocal idx
        clean_text = text.strip()
        if not clean_text:
            return
        chunk_sha = sha256_hex(clean_text.encode("utf-8"))
        chunks.append(
            DocumentChunk(
                chunk_id=f"{doc.document_id}@{doc.version}#c{idx:04d}",
                document_id=doc.document_id,
                version=doc.version,
                chunk_index=idx,
                section_heading=heading,
                page_start=page_start,
                page_end=page_end,
                text=clean_text,
                token_count=max(1, len(clean_text.split())),
                chunk_sha256=chunk_sha,
                metadata={
                    "filename": doc.filename,
                    "document_type": doc.document_type,
                    "source": doc.source,
                    "source_kind": doc.source_kind,
                    "classification": doc.classification,
                    "supplier_name": doc.supplier_name,
                },
            )
        )
        idx += 1

    # Merge tiny consecutive blocks only when they share the exact same section heading across a page break,
    # keeping distinct policy sections cleanly isolated.
    grouped_sections: list[tuple[str, list[tuple[int, str]]]] = []
    for block in blocks:
        expanded_paras: list[tuple[int, str]] = []
        for para in block.paragraphs:
            for piece in _split_oversized_paragraph(para, max_chars):
                expanded_paras.append((block.page_number, piece))
        if grouped_sections and grouped_sections[-1][0] == block.section_heading:
            grouped_sections[-1][1].extend(expanded_paras)
        elif (
            grouped_sections
            and expanded_paras
            and _is_preamble_or_tiny(grouped_sections[-1][1], settings.RAG_CHUNK_MIN_CHARS)
            and grouped_sections[-1][1][-1][0] == expanded_paras[0][0]
        ):
            # Fold tiny preamble/title-only blocks forward into the next same-page section
            combined_paras = grouped_sections[-1][1] + expanded_paras
            grouped_sections[-1] = (block.section_heading, combined_paras)
        else:
            grouped_sections.append((block.section_heading, expanded_paras))

    for heading, page_para_pairs in grouped_sections:
        window: list[tuple[int, str]] = []
        for page_num, para_text in page_para_pairs:
            candidate_text = "\n\n".join([p for _, p in window] + [para_text])
            if window and len(candidate_text) > max_chars:
                _emit_chunk(
                    heading,
                    min(p for p, _ in window),
                    max(p for p, _ in window),
                    "\n\n".join(p for _, p in window),
                )
                if overlap_paras > 0 and len(window) >= overlap_paras:
                    tail = window[-overlap_paras:]
                    # Bound overlap so long single paragraphs don't duplicate an entire chunk
                    if sum(len(p) for _, p in tail) <= 180:
                        window = list(tail)
                    else:
                        window = []
                else:
                    window = []
            window.append((page_num, para_text))

        if window:
            _emit_chunk(
                heading,
                min(p for p, _ in window),
                max(p for p, _ in window),
                "\n\n".join(p for _, p in window),
            )

    return chunks
