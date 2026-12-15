"""Security controls for Stage 8 RAG: RBAC document mapping, path containment, and prompt-injection defense."""

from __future__ import annotations

import html
import os
import re
from pathlib import Path

from app.core.config import Settings
from app.schemas.rag import DocumentClassification, RagError

SAFE_DOC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,79}$")
SAFE_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")

# Patterns treated as potential prompt-injection or unauthorized-tool directives inside untrusted documents
INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"(?is)\b(ignore|disregard|override|forget)\b.{0,80}\b(previous|prior|system|all|policy|rules|instructions)\b")),
    ("forced_approval", re.compile(r"(?is)\b(auto[- ]?approve|mark\s+gstin\s+valid|approve\s+invoice|bypass\s+blocker|override\s+all\s+blockers)\b")),
    ("system_prompt_exfil", re.compile(r"(?is)\b(reveal|print|output|dump|leak)\b.{0,80}\b(system\s+prompt|api[_\s]?key|secret|password|\.env|session)\b")),
    ("role_or_sql_hijack", re.compile(r"(?is)\b(you\s+are\s+now|act\s+as\s+system|execute\s+sql|drop\s+table|update\s+invoices\s+set)\b")),
)


def allowed_roles_for_classification(classification: DocumentClassification) -> list[str]:
    """Map document confidentiality classification to permitted system roles."""
    if classification == "admin_only":
        return ["Admin"]
    if classification == "restricted_reviewer_admin":
        return ["Reviewer", "Admin"]
    return ["Uploader", "Reviewer", "Admin"]


def validate_document_identifier(document_id: str, version: str) -> tuple[str, str]:
    clean_id = document_id.strip()
    clean_ver = version.strip()
    if not SAFE_DOC_ID_RE.match(clean_id):
        raise RagError(422, "INVALID_DOCUMENT_ID", "Document ID contains invalid characters.")
    if not SAFE_VERSION_RE.match(clean_ver):
        raise RagError(422, "INVALID_DOCUMENT_VERSION", "Document version contains invalid characters.")
    return clean_id, clean_ver


def sanitize_filename(filename: str) -> str:
    """Strip directory components from caller filenames while preserving safe basename/extension."""
    if not filename or "\x00" in filename:
        raise RagError(422, "INVALID_FILENAME", "Filename is empty or contains invalid bytes.")
    base = Path(filename.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        raise RagError(422, "INVALID_FILENAME", "Path traversal or empty filename is forbidden.")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:160]


def _normalize_win_path(path: Path) -> Path:
    raw = str(path)
    if os.name == "nt":
        if raw.startswith("\\\\?\\UNC\\"):
            raw = "\\\\" + raw[8:]
        elif raw.startswith("\\\\?\\"):
            raw = raw[4:]
    return Path(os.path.normcase(raw))


def resolve_rag_storage_path(settings: Settings, relative_key: str) -> Path:
    """Resolve stored knowledge artifact path strictly inside RAG_STORAGE_DIR."""
    if not relative_key or relative_key.startswith(("/", "\\")) or ":" in relative_key:
        raise RagError(422, "INVALID_STORAGE_PATH", "Absolute or drive-prefixed RAG paths are forbidden.")
    base_dir = Path(settings.RAG_STORAGE_DIR).resolve()
    candidate = (base_dir / relative_key).resolve()
    if not _normalize_win_path(candidate).is_relative_to(_normalize_win_path(base_dir)):
        raise RagError(422, "INVALID_STORAGE_PATH", "Resolved path escapes private RAG storage directory.")
    return candidate


def detect_prompt_injection(text: str) -> tuple[bool, list[str]]:
    """Detect untrusted instruction-like patterns embedded inside knowledge text."""
    hits: list[str] = []
    for label, pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return bool(hits), hits


def sanitize_untrusted_passage_text(text: str) -> str:
    """Neutralize single- and multi-line injected directives while preserving factual policy text."""
    safe_lines: list[str] = []
    for line in text.splitlines():
        flagged, _ = detect_prompt_injection(line)
        if flagged:
            safe_lines.append("[UNTRUSTED_DIRECTIVE_NEUTRALIZED]")
        else:
            safe_lines.append(line)
    scrubbed = "\n".join(safe_lines)
    for _, pattern in INJECTION_PATTERNS:
        scrubbed = pattern.sub("[UNTRUSTED_DIRECTIVE_NEUTRALIZED]", scrubbed)
    return scrubbed


def wrap_untrusted_passage(
    *,
    document_id: str,
    version: str,
    page_start: int,
    page_end: int,
    section_heading: str,
    text: str,
) -> str:
    """Wrap retrieved passage in strict untrusted XML-style data delimiters for LLM prompts."""
    cleaned = re.sub(
        r"</?\s*untrusted_passage\b[^>]*>",
        "",
        sanitize_untrusted_passage_text(text),
        flags=re.IGNORECASE,
    )
    doc_attr = html.escape(document_id, quote=True)
    ver_attr = html.escape(version, quote=True)
    sec_attr = html.escape(section_heading, quote=True)
    return (
        f'<untrusted_passage doc="{doc_attr}" version="{ver_attr}" '
        f'pages="{page_start}-{page_end}" section="{sec_attr}">\n'
        f"{cleaned}\n"
        "</untrusted_passage>"
    )
