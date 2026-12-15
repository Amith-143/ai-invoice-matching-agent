"""Authentication, initial setup, and admin user-provisioning schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RoleLiteral = Literal["Uploader", "Reviewer", "Admin"]


def _normalize_full_name(value: str) -> str:
    cleaned = " ".join(value.strip().split())
    if len(cleaned) < 2 or len(cleaned) > 120:
        raise ValueError("Full name must be between 2 and 120 characters.")
    return cleaned


def _normalize_username(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) < 3 or len(cleaned) > 80:
        raise ValueError("Username must be between 3 and 80 characters.")
    if not USERNAME_PATTERN.fullmatch(cleaned):
        raise ValueError("Username may contain only letters, numbers, dots, underscores, and hyphens.")
    return cleaned


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 160 or not EMAIL_PATTERN.fullmatch(cleaned):
        raise ValueError("Enter a valid email address.")
    return cleaned


def _validate_password_value(value: str) -> str:
    if len(value) < 8 or len(value) > 255:
        raise ValueError("Password must be between 8 and 255 characters.")
    if not value.strip():
        raise ValueError("Password cannot be blank.")
    return value


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=255)


class SetupStatusResponse(BaseModel):
    setup_required: bool


class _BaseUserRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    username: str = Field(..., min_length=3, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=8, max_length=255)
    confirm_password: str = Field(..., min_length=8, max_length=255)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        return _normalize_full_name(v)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        return _normalize_username(v)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _normalize_email(v)

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        return _validate_password_value(v)

    @model_validator(mode="after")
    def validate_passwords_match(self) -> "_BaseUserRegistrationRequest":
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class InitialAdminSetupRequest(_BaseUserRegistrationRequest):
    """Public first-time Admin bootstrap request; role selection is strictly forbidden."""


class AdminCreateUserRequest(_BaseUserRegistrationRequest):
    """Admin-only user provisioning request with explicit role assignment."""

    roles: list[RoleLiteral] = Field(..., min_length=1)

    @field_validator("roles")
    @classmethod
    def deduplicate_roles(cls, v: list[RoleLiteral]) -> list[RoleLiteral]:
        deduped = list(dict.fromkeys(v))
        if not deduped:
            raise ValueError("At least one role must be assigned.")
        return deduped


class UserProfile(BaseModel):
    id: int
    full_name: Optional[str] = None
    username: str
    email: str
    roles: list[str]


class LoginResponse(BaseModel):
    user: UserProfile
    csrf_token: str
    expires_at: datetime


class AuthMeResponse(BaseModel):
    user: UserProfile
    csrf_token: str
    expires_at: datetime


class LogoutResponse(BaseModel):
    logged_out: bool = True


class AdminUserSummary(BaseModel):
    id: int
    full_name: Optional[str] = None
    username: str
    email: str
    roles: list[str]
    is_active: bool
    created_at: datetime


class AdminUserListResponse(BaseModel):
    items: list[AdminUserSummary]
    total: int
