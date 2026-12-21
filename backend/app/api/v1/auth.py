"""Authentication endpoints: register, login, refresh, logout, and current user."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    enforce_auth_rate_limit,
    get_audit_service,
    get_client_context,
    get_current_user,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.schemas.common import ErrorResponse
from app.services.audit_service import AuditService, ClientContext
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_service(
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    """Dependency provider constructing an AuthService bound to the request session."""
    return AuthService(
        user_repo=UserRepository(db),
        token_repo=RefreshTokenRepository(db),
        audit_service=audit_service,
        settings=settings,
    )


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
    dependencies=[Depends(enforce_auth_rate_limit("auth:register"))],
    responses={
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "Self-registration as admin is forbidden.",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Email already registered.",
        },
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "model": ErrorResponse,
            "description": "Rate limit exceeded.",
        },
    },
)
def register(
    payload: RegisterRequest,
    service: AuthService = Depends(get_auth_service),
    client_context: ClientContext = Depends(get_client_context),
) -> UserResponse:
    """Create a new developer or viewer account. Admin self-registration is blocked."""
    user = service.register(payload, client_context=client_context)
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and issue access/refresh tokens",
    dependencies=[Depends(enforce_auth_rate_limit("auth:login"))],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Invalid credentials.",
        },
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "Account is inactive.",
        },
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "model": ErrorResponse,
            "description": "Rate limit exceeded.",
        },
    },
)
def login(
    payload: LoginRequest,
    service: AuthService = Depends(get_auth_service),
    client_context: ClientContext = Depends(get_client_context),
) -> TokenResponse:
    """Verify credentials and return a JWT access token and rotating refresh token."""
    return service.login(payload, client_context=client_context)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Rotate refresh token and issue a new token pair",
    dependencies=[Depends(enforce_auth_rate_limit("auth:refresh"))],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Invalid, expired, or revoked refresh token.",
        },
        status.HTTP_429_TOO_MANY_REQUESTS: {
            "model": ErrorResponse,
            "description": "Rate limit exceeded.",
        },
    },
)
def refresh_tokens(
    payload: RefreshTokenRequest,
    service: AuthService = Depends(get_auth_service),
    client_context: ClientContext = Depends(get_client_context),
) -> TokenResponse:
    """Rotate a valid refresh token and return new access and refresh tokens."""
    return service.refresh(payload.refresh_token, client_context=client_context)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Revoke refresh token(s) and log out",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Authentication required.",
        },
    },
)
def logout(
    payload: LogoutRequest | None = None,
    current_user: User = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
    client_context: ClientContext = Depends(get_client_context),
) -> MessageResponse:
    """Revoke the provided refresh token, or all active sessions if omitted."""
    service.logout(
        current_user=current_user,
        raw_refresh_token=payload.refresh_token if payload else None,
        client_context=client_context,
    )
    return MessageResponse(message="Logged out successfully.")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get the authenticated user profile",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Authentication required.",
        },
    },
)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return profile details for the currently authenticated user."""
    return UserResponse.model_validate(current_user)
