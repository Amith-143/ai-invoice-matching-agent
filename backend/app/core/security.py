"""Cryptographic helpers for Argon2id password hashing, tokens, and SHA-256."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_password_hasher = PasswordHasher()


def hash_password(plain_password: str) -> str:
    """Hash a user password using Argon2id."""
    if not plain_password or len(plain_password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a URL-safe cryptographically random token."""
    return secrets.token_urlsafe(nbytes)


def sha256_hex(value: str | bytes) -> str:
    """Return lowercase 64-char SHA-256 hex digest."""
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(raw).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two strings in constant time to prevent timing attacks."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def derive_csrf_token(session_id_hash: str, csrf_secret: str) -> str:
    """Derive a deterministic per-session CSRF token via HMAC-SHA256 without storing plaintext in DB."""
    if not csrf_secret:
        raise ValueError("CSRF_SECRET must be configured.")
    return hmac.new(
        csrf_secret.encode("utf-8"),
        session_id_hash.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
