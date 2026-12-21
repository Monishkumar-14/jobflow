"""Unit and integration tests for authentication, JWT, Argon2, rate limiting, and audit logs."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.core.rate_limit import auth_rate_limiter
from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import AuditLog, RefreshToken, User, UserRole


def test_argon2_hashing_and_verification() -> None:
    hashed = hash_password("MySecurePass123")
    assert hashed.startswith("$argon2id$")
    assert verify_password("MySecurePass123", hashed) is True
    assert verify_password("WrongPass123", hashed) is False
    assert verify_password("MySecurePass123", "not-a-valid-hash") is False


def test_production_requires_strong_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production")

    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret_key="too-short")

    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            jwt_secret_key="change_me_this_is_a_long_placeholder_secret_value",
        )

    valid = Settings(
        environment="production",
        jwt_secret_key="x" * 48,
    )
    assert valid.jwt_secret_key == "x" * 48


def test_register_login_me_refresh_and_logout_flow(
    client: TestClient,
    db_session: Session,
) -> None:
    # 1. Register a developer account
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "Ada@Example.com",
            "full_name": "Ada Lovelace",
            "password": "StrongPassword1",
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["email"] == "ada@example.com"
    assert reg_data["role"] == "developer"
    assert "password" not in reg_data
    assert "password_hash" not in reg_data

    # 2. Duplicate registration returns 409
    dup_resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "ada@example.com",
            "full_name": "Ada Duplicate",
            "password": "StrongPassword1",
        },
    )
    assert dup_resp.status_code == 409

    # 3. Login issues access + refresh token pair
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "ada@example.com", "password": "StrongPassword1"},
    )
    assert login_resp.status_code == 200
    tokens = login_resp.json()
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == 900
    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]

    # Raw refresh token must never be stored in the DB
    stored_tokens = list(db_session.scalars(select(RefreshToken)).all())
    assert len(stored_tokens) == 1
    assert stored_tokens[0].token_hash != refresh_token

    # 4. GET /auth/me returns profile without password hash
    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["email"] == "ada@example.com"
    assert me_data["last_login_at"] is not None
    assert "password_hash" not in me_data

    # 5. Access token cannot be used as refresh token and vice versa
    bad_me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {refresh_token}"},
    )
    assert bad_me.status_code == 401

    bad_refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": access_token})
    assert bad_refresh.status_code == 401

    # 6. Refresh rotates the refresh token
    refresh_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 200
    rotated = refresh_resp.json()
    assert rotated["refresh_token"] != refresh_token

    # 7. Reusing the old rotated refresh token fails and revokes all active sessions
    reuse_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert reuse_resp.status_code == 401

    after_reuse = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": rotated["refresh_token"]},
    )
    assert after_reuse.status_code == 401

    # 8. Login again and logout cleanly
    login_again = client.post(
        "/api/v1/auth/login",
        json={"email": "ada@example.com", "password": "StrongPassword1"},
    ).json()
    logout_resp = client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": login_again["refresh_token"]},
        headers={"Authorization": f"Bearer {login_again['access_token']}"},
    )
    assert logout_resp.status_code == 200

    refresh_after_logout = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": login_again["refresh_token"]},
    )
    assert refresh_after_logout.status_code == 401

    # 9. Audit trail captured key actions without leaking secrets
    audit_actions = [entry.action for entry in db_session.scalars(select(AuditLog)).all()]
    assert "auth.register" in audit_actions
    assert "auth.login" in audit_actions
    assert "auth.token.refreshed" in audit_actions
    assert "auth.token.reuse_detected" in audit_actions
    assert "auth.logout" in audit_actions


def test_cannot_self_register_as_admin(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "attacker@example.com",
            "full_name": "Sneaky User",
            "password": "StrongPassword1",
            "role": "admin",
        },
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "FORBIDDEN"


def test_register_rejects_weak_password(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "weak@example.com",
            "full_name": "Weak Pass",
            "password": "onlyletters",
        },
    )
    assert resp.status_code == 422


def test_login_invalid_credentials_and_inactive_account(
    client: TestClient,
    make_user,
) -> None:
    make_user("inactive@example.com", is_active=False)

    wrong_user = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "StrongPassword1"},
    )
    assert wrong_user.status_code == 401

    inactive_wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@example.com", "password": "WrongPassword1"},
    )
    assert inactive_wrong_pw.status_code == 401

    inactive_right_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@example.com", "password": "StrongPass123"},
    )
    assert inactive_right_pw.status_code == 403


def test_expired_access_token_is_rejected(client: TestClient, dev_user: User) -> None:
    settings = get_settings()
    now = datetime.now(UTC) - timedelta(hours=2)
    expired = jwt.encode(
        {
            "sub": str(dev_user.id),
            "role": dev_user.role.value,
            "type": "access",
            "jti": str(uuid.uuid4()),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401

    # Also verify decode_token helper rejects wrong token type directly
    access_token, _, _ = create_access_token(user_id=dev_user.id, role=dev_user.role)
    with pytest.raises(UnauthorizedError):
        decode_token(access_token, expected_type="refresh")


def test_auth_login_rate_limiting(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_rate_limiter.reset()
    monkeypatch.setenv("AUTH_RATE_LIMIT_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("AUTH_RATE_LIMIT_WINDOW_SECONDS", "60")
    get_settings.cache_clear()

    payload = {"email": "nobody@example.com", "password": "WrongPassword1"}
    assert client.post("/api/v1/auth/login", json=payload).status_code == 401
    assert client.post("/api/v1/auth/login", json=payload).status_code == 401
    limited = client.post("/api/v1/auth/login", json=payload)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert "Retry-After" in limited.headers


def test_register_viewer_role_allowed(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "viewer@example.com",
            "full_name": "Read Only",
            "password": "StrongPassword1",
            "role": UserRole.VIEWER.value,
        },
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "viewer"
