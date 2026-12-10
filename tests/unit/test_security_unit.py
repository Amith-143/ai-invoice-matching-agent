"""Unit tests for Argon2id password hashing, constant-time checks, CSRF derivation, and log redaction."""

from __future__ import annotations

import pytest

from app.core.logging import redact_dict
from app.core.security import (
    constant_time_equals,
    derive_csrf_token,
    hash_password,
    sha256_hex,
    verify_password,
)


def test_argon2id_hash_and_verify() -> None:
    hashed = hash_password("DeccanRetail#2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password("DeccanRetail#2026", hashed) is True
    assert verify_password("WrongPassword", hashed) is False
    assert verify_password("", hashed) is False
    assert verify_password("DeccanRetail#2026", "corrupted-hash") is False


def test_short_password_rejected() -> None:
    with pytest.raises(ValueError, match="at least 8 characters"):
        hash_password("short")


def test_csrf_derivation_and_constant_time_compare() -> None:
    s_hash = sha256_hex("raw-session-token")
    t1 = derive_csrf_token(s_hash, "test-csrf-secret")
    t2 = derive_csrf_token(s_hash, "test-csrf-secret")
    t3 = derive_csrf_token(sha256_hex("other-session"), "test-csrf-secret")
    assert t1 == t2
    assert t1 != t3
    assert constant_time_equals(sha256_hex(t1), sha256_hex(t2)) is True
    assert constant_time_equals(sha256_hex(t1), sha256_hex(t3)) is False


def test_log_redaction_masks_sensitive_keys() -> None:
    masked = redact_dict(
        {
            "username": "reviewer1",
            "password": "secret-value",
            "csrf_token": "abc",
            "nested": {"gemini_api_key": "xyz", "invoice_id": 42},
        }
    )
    assert masked["username"] == "reviewer1"
    assert masked["password"] == "[REDACTED]"
    assert masked["csrf_token"] == "[REDACTED]"
    assert masked["nested"]["gemini_api_key"] == "[REDACTED]"
    assert masked["nested"]["invoice_id"] == 42
