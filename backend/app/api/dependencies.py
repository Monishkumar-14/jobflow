"""Reusable FastAPI dependencies for authentication, RBAC, rate limiting, and audit context."""

import uuid
from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.rate_limit import auth_rate_limiter
from app.core.security import decode_token
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.user_repository import UserRepository
from app.services.audit_service import AuditService, ClientContext

_bearer_scheme = HTTPBearer(auto_error=False, scheme_name="BearerAuth")


def get_client_context(request: Request) -> ClientContext:
    """Extract client IP address and truncated User-Agent for audit and session tracking."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        ip_address = forwarded.split(",")[0].strip()[:64]
    elif request.client is not None:
        ip_address = request.client.host[:64]
    else:
        ip_address = None

    user_agent = request.headers.get("User-Agent")
    return ClientContext(
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
    )


def get_audit_service(db: Session = Depends(get_db)) -> AuditService:
    """Provide an AuditService bound to the current DB session."""
    return AuditService(AuditLogRepository(db))


def enforce_auth_rate_limit(scope: str) -> Callable[[Request, Settings], None]:
    """Dependency factory enforcing per-IP sliding-window rate limits on auth routes."""

    def _check(request: Request, settings: Settings = Depends(get_settings)) -> None:
        if not settings.auth_rate_limit_enabled:
            return
        ctx = get_client_context(request)
        key = f"{scope}:{ctx.ip_address or 'unknown'}"
        auth_rate_limiter.check(
            key,
            max_attempts=settings.auth_rate_limit_max_attempts,
            window_seconds=settings.auth_rate_limit_window_seconds,
        )

    return _check


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Validate Bearer access token and return the authenticated active User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authentication credentials were not provided.")

    payload = decode_token(
        credentials.credentials,
        expected_type="access",
        settings=settings,
    )
    user_id = uuid.UUID(str(payload["sub"]))
    user = UserRepository(db).get_by_id(user_id)

    if user is None:
        raise UnauthorizedError("User associated with this token no longer exists.")
    if not user.is_active:
        raise UnauthorizedError("User account is inactive.")

    return user


def require_roles(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Dependency factory enforcing that the current user holds one of allowed_roles."""
    allowed = frozenset(allowed_roles)

    def _authorize(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise ForbiddenError("Insufficient role permissions for this action.")
        return current_user

    return _authorize
