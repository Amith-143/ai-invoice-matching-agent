"""Authentication schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=255)


class UserProfile(BaseModel):
    id: int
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
