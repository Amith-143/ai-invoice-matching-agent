"""Private local PDF upload storage with path-traversal protection and SHA-256 layout."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings


class StoragePathError(ValueError):
    """Raised when a storage key violates private directory containment."""


def build_storage_key(file_sha256: str, *, now: datetime | None = None) -> str:
    """Build a safe internal storage key (<yyyy>/<mm>/<sha256>.pdf), ignoring client filenames."""
    clean_sha = file_sha256.strip().lower()
    if len(clean_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_sha):
        raise StoragePathError("Invalid SHA-256 hex digest for storage key.")
    ts = now or datetime.now(timezone.utc)
    return f"{ts.strftime('%Y')}/{ts.strftime('%m')}/{clean_sha}.pdf"


def _normalize_resolved_path(path: Path) -> Path:
    """Strip Win32 extended-length prefixes (\\\\?\\) so resolve() comparisons stay consistent."""
    raw = str(path)
    if os.name == "nt":
        if raw.startswith("\\\\?\\UNC\\"):
            raw = "\\\\" + raw[8:]
        elif raw.startswith("\\\\?\\"):
            raw = raw[4:]
    return Path(os.path.normcase(raw))


def resolve_storage_path(settings: Settings, storage_key: str) -> Path:
    """Resolve a storage key strictly within settings.UPLOAD_STORAGE_DIR."""
    if not storage_key or storage_key.startswith(("/", "\\")) or ":" in storage_key:
        raise StoragePathError("Absolute or drive-prefixed storage paths are forbidden.")
    base_dir = Path(settings.UPLOAD_STORAGE_DIR).resolve()
    candidate = (base_dir / storage_key).resolve()
    if not _normalize_resolved_path(candidate).is_relative_to(_normalize_resolved_path(base_dir)):
        raise StoragePathError("Resolved storage path escapes private upload directory.")
    return candidate


def store_pdf_bytes(
    settings: Settings,
    *,
    file_sha256: str,
    raw_bytes: bytes,
    now: datetime | None = None,
) -> tuple[str, bool]:
    """Atomically store PDF bytes if absent and return (storage_key, created_new_file)."""
    Path(settings.UPLOAD_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
    storage_key = build_storage_key(file_sha256, now=now)
    target_path = resolve_storage_path(settings, storage_key)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists():
        # Identical SHA-256 content already safely persisted
        return storage_key, False

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(str(target_path), flags, 0o600)
    except FileExistsError:
        return storage_key, False

    try:
        with os.fdopen(fd, "wb") as handle:
            view = memoryview(raw_bytes)
            written = 0
            while written < len(raw_bytes):
                written += handle.write(view[written:])
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            target_path.unlink()
        except OSError:
            pass
        raise
    return storage_key, True


def delete_stored_pdf(settings: Settings, storage_key: str) -> bool:
    """Safely remove a single stored PDF by relative key strictly inside UPLOAD_STORAGE_DIR."""
    target_path = resolve_storage_path(settings, storage_key)
    try:
        if target_path.is_file():
            target_path.unlink()
            return True
    except OSError:
        return False
    return False


def read_stored_pdf_bytes(settings: Settings, storage_key: str) -> bytes:
    """Read stored PDF bytes securely from the private upload directory."""
    target_path = resolve_storage_path(settings, storage_key)
    if not target_path.is_file():
        raise FileNotFoundError(f"Stored PDF document not found for key '{storage_key}'.")
    return target_path.read_bytes()
