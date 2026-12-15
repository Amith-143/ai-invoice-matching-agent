"""Structured JSON logging with automatic redaction of sensitive fields."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

REDACTED_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "secret",
        "session_id",
        "session_token",
        "csrf_token",
        "csrf_token_hash",
        "authorization",
        "cookie",
        "api_key",
        "gemini_api_key",
        "raw_response",
        "raw_response_json",
    }
)


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys before emitting structured logs."""
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if k.lower() in REDACTED_KEYS or any(term in k.lower() for term in ("password", "secret", "token", "api_key")):
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = redact_dict(v)
        else:
            cleaned[k] = v
    return cleaned


class JsonFormatter(logging.Formatter):
    """Emit structured single-line JSON log records without leaking secrets."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_data", None)
        if isinstance(extra, dict):
            payload["context"] = redact_dict(extra)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with JSON formatting without disturbing external handlers."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    setattr(handler, "_app_json_handler", True)
    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_app_json_handler", False):
            root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level.upper())
