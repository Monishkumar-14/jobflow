"""Business logic for user registration, authentication, token rotation, and logout."""

import uuid
from datetime import UTC, datetime

from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError, ForbiddenError, UnauthorizedError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    verify_dummy_password,
    verify_password,
)
from app.models.enums import AuditStatus, UserRole
from app.models.user import User
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse
from app.services.audit_service import AuditService, ClientContext


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class AuthService:
    """Orchestrates identity workflows with Argon2id hashing and rotating refresh tokens."""

    def __init__(
        self,
        user_repo: UserRepository,
        token_repo: RefreshTokenRepository,
        audit_service: AuditService,
        settings: Settings | None = None,
    ) -> None:
        self._user_repo = user_repo
        self._token_repo = token_repo
        self._audit = audit_service
        self._settings = settings or get_settings()

    def register(self, payload: RegisterRequest, *, client_context: ClientContext) -> User:
        if payload.role == UserRole.ADMIN:
            self._audit.record(
                action="auth.register",
                resource_type="user",
                status=AuditStatus.DENIED,
                client_context=client_context,
                details={"reason": "admin_self_registration_blocked"},
            )
            raise ForbiddenError("Self-registration as administrator is not permitted.")

        if self._user_repo.get_by_email(payload.email) is not None:
            self._audit.record(
                action="auth.register",
                resource_type="user",
                status=AuditStatus.FAILURE,
                client_context=client_context,
                details={"reason": "email_already_exists"},
            )
            raise ConflictError("An account with this email already exists.")

        user = self._user_repo.create(
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            role=payload.role,
        )
        self._audit.record(
            action="auth.register",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"role": user.role.value},
        )
        return user

    def login(self, payload: LoginRequest, *, client_context: ClientContext) -> TokenResponse:
        user = self._user_repo.get_by_email(payload.email)
        if user is None:
            verify_dummy_password(payload.password)
            self._audit.record(
                action="auth.login",
                resource_type="session",
                status=AuditStatus.FAILURE,
                client_context=client_context,
                details={"reason": "invalid_credentials"},
            )
            raise UnauthorizedError("Invalid email or password.")

        if not verify_password(payload.password, user.password_hash):
            self._audit.record(
                action="auth.login",
                resource_type="session",
                actor_user_id=user.id,
                resource_id=user.id,
                status=AuditStatus.FAILURE,
                client_context=client_context,
                details={"reason": "invalid_credentials"},
            )
            raise UnauthorizedError("Invalid email or password.")

        if not user.is_active:
            self._audit.record(
                action="auth.login",
                resource_type="session",
                actor_user_id=user.id,
                resource_id=user.id,
                status=AuditStatus.DENIED,
                client_context=client_context,
                details={"reason": "account_inactive"},
            )
            raise ForbiddenError("This account is inactive.")

        now = datetime.now(UTC)
        new_hash = (
            hash_password(payload.password) if password_needs_rehash(user.password_hash) else None
        )
        self._user_repo.update_login_metadata(
            user,
            last_login_at=now,
            new_password_hash=new_hash,
        )

        token_pair = self._issue_token_pair(user, client_context=client_context)
        self._audit.record(
            action="auth.login",
            resource_type="session",
            actor_user_id=user.id,
            resource_id=user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"role": user.role.value},
        )
        return token_pair

    def refresh(
        self,
        raw_refresh_token: str,
        *,
        client_context: ClientContext,
    ) -> TokenResponse:
        claims = decode_token(
            raw_refresh_token,
            expected_type="refresh",
            settings=self._settings,
        )
        user_id = uuid.UUID(str(claims["sub"]))
        token_digest = hash_token(raw_refresh_token)
        stored = self._token_repo.get_by_hash(token_digest)
        now = datetime.now(UTC)

        if stored is None or stored.user_id != user_id:
            raise UnauthorizedError("Invalid refresh token.")

        if stored.revoked_at is not None:
            # Refresh-token reuse detected: revoke all active sessions for this user.
            revoked_count = self._token_repo.revoke_all_for_user(user_id, revoked_at=now)
            self._audit.record(
                action="auth.token.reuse_detected",
                resource_type="session",
                actor_user_id=user_id,
                resource_id=stored.id,
                status=AuditStatus.DENIED,
                client_context=client_context,
                details={"revoked_sessions": revoked_count},
            )
            raise UnauthorizedError("Refresh token has been revoked. Please sign in again.")

        if _as_utc(stored.expires_at) <= now:
            self._token_repo.revoke(stored, revoked_at=now)
            raise UnauthorizedError("Refresh token has expired.")

        user = self._user_repo.get_by_id(user_id)
        if user is None or not user.is_active:
            self._token_repo.revoke(stored, revoked_at=now)
            raise UnauthorizedError("Account is unavailable or inactive.")

        access_token, _, expires_in = create_access_token(
            user_id=user.id,
            role=user.role,
            settings=self._settings,
        )
        new_refresh, new_jti, new_expires_at = create_refresh_token(
            user_id=user.id,
            role=user.role,
            settings=self._settings,
        )

        self._token_repo.revoke(stored, revoked_at=now, replaced_by_jti=new_jti)
        self._token_repo.create(
            user_id=user.id,
            jti=new_jti,
            token_hash=hash_token(new_refresh),
            expires_at=new_expires_at,
            ip_address=client_context.ip_address,
            user_agent=client_context.user_agent,
        )
        self._audit.record(
            action="auth.token.refreshed",
            resource_type="session",
            actor_user_id=user.id,
            resource_id=stored.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
        )
        return TokenResponse(
            access_token=access_token,
            refresh_token=new_refresh,
            expires_in=expires_in,
        )

    def logout(
        self,
        *,
        current_user: User,
        raw_refresh_token: str | None,
        client_context: ClientContext,
    ) -> None:
        now = datetime.now(UTC)
        revoked_scope = "all"

        if raw_refresh_token is not None:
            stored = self._token_repo.get_by_hash(hash_token(raw_refresh_token))
            if (
                stored is not None
                and stored.user_id == current_user.id
                and stored.revoked_at is None
            ):
                self._token_repo.revoke(stored, revoked_at=now)
            revoked_scope = "single"
        else:
            self._token_repo.revoke_all_for_user(current_user.id, revoked_at=now)

        self._audit.record(
            action="auth.logout",
            resource_type="session",
            actor_user_id=current_user.id,
            resource_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"scope": revoked_scope},
        )

    def _issue_token_pair(self, user: User, *, client_context: ClientContext) -> TokenResponse:
        access_token, _, expires_in = create_access_token(
            user_id=user.id,
            role=user.role,
            settings=self._settings,
        )
        refresh_token, refresh_jti, refresh_expires_at = create_refresh_token(
            user_id=user.id,
            role=user.role,
            settings=self._settings,
        )
        self._token_repo.create(
            user_id=user.id,
            jti=refresh_jti,
            token_hash=hash_token(refresh_token),
            expires_at=refresh_expires_at,
            ip_address=client_context.ip_address,
            user_agent=client_context.user_agent,
        )
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
        )
