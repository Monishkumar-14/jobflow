"""Pydantic schemas for authentication, tokens, and user profiles."""

import re
import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import UserRole

_LETTER_RE = re.compile(r"[A-Za-z]")
_DIGIT_RE = re.compile(r"\d")


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class RegisterRequest(BaseModel):
    """Request payload for registering a new user account."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr = Field(..., max_length=255, examples=["dev@example.com"])
    full_name: str = Field(..., min_length=1, max_length=150, examples=["Ada Lovelace"])
    password: str = Field(..., min_length=8, max_length=128, examples=["StrongPass123"])
    role: UserRole = Field(
        default=UserRole.DEVELOPER,
        description="Self-registration permits 'developer' or 'viewer' only (never 'admin').",
    )

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).lower()

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Full name must not be blank.")
        return value

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        if not _LETTER_RE.search(value) or not _DIGIT_RE.search(value):
            raise ValueError("Password must contain at least one letter and one digit.")
        return value


class LoginRequest(BaseModel):
    """Request payload for authenticating with email and password."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr = Field(..., max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).lower()


class RefreshTokenRequest(BaseModel):
    """Request payload for exchanging a refresh token for a new token pair."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1, max_length=4096)


class LogoutRequest(BaseModel):
    """Optional refresh token to revoke during logout (omit to revoke all sessions)."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=1, max_length=4096)


class UserResponse(BaseModel):
    """Public user representation. Never includes password_hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def normalize_required_timestamps(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized

    @field_validator("last_login_at", mode="after")
    @classmethod
    def normalize_optional_timestamp(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)


class TokenResponse(BaseModel):
    """Access and refresh token pair issued upon login or token refresh."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Access token lifetime in seconds.")


class MessageResponse(BaseModel):
    """Simple confirmation response payload."""

    message: str
