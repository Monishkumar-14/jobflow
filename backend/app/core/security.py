"""Password hashing (Argon2id), JWT creation/verification, and token hashing."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.models.enums import UserRole

TokenType = Literal["access", "refresh"]

# Argon2id with library defaults (memory_cost=65536 KiB, time_cost=3, parallelism=4).
_password_hasher = PasswordHasher()
# Precomputed dummy hash prevents timing-based user enumeration on unknown emails.
_DUMMY_PASSWORD_HASH = _password_hasher.hash("jobflow-dummy-password-for-timing-parity")


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Execute an Argon2id verification against a dummy hash for timing parity."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def password_needs_rehash(password_hash: str) -> bool:
    """Return True if the stored hash uses outdated Argon2 parameters."""
    try:
        return _password_hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def hash_token(raw_token: str) -> str:
    """Return a SHA-256 hex digest so raw refresh tokens are never persisted."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    *,
    user_id: uuid.UUID,
    role: UserRole,
    settings: Settings | None = None,
) -> tuple[str, str, int]:
    """Create a signed JWT access token. Returns (token, jti, expires_in_seconds)."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=cfg.jwt_access_token_expire_minutes)
    expires_at = now + expires_delta
    jti = str(uuid.uuid4())

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role.value,
        "type": "access",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)
    return token, jti, int(expires_delta.total_seconds())


def create_refresh_token(
    *,
    user_id: uuid.UUID,
    role: UserRole,
    settings: Settings | None = None,
) -> tuple[str, str, datetime]:
    """Create a signed JWT refresh token. Returns (token, jti, expires_at_utc)."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=cfg.jwt_refresh_token_expire_days)
    jti = str(uuid.uuid4())

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role.value,
        "type": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)
    return token, jti, expires_at


def decode_token(
    token: str,
    *,
    expected_type: TokenType,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Decode and validate a JWT token, enforcing token type and required claims."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "jti", "exp", "iat", "type"]},
        )
    except InvalidTokenError as exc:
        raise UnauthorizedError("Invalid or expired token.") from exc

    if payload.get("type") != expected_type:
        raise UnauthorizedError(f"Expected a {expected_type} token.")

    try:
        uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise UnauthorizedError("Invalid token subject.") from exc

    return payload
