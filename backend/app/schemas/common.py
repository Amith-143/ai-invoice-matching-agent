"""Common API response envelopes."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel


class ErrorEnvelope(BaseModel):
    error_code: str
    message: str
    details: Optional[dict[str, Any]] = None


class HealthResponse(BaseModel):
    status: str
    database: str
