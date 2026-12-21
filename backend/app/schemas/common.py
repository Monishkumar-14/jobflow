"""Shared API response schemas (health check, pagination, error envelope)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Structured error detail object returned for all API errors."""

    code: str = Field(..., examples=["NOT_FOUND"])
    message: str = Field(
        ...,
        examples=["Job '00000000-0000-0000-0000-000000000000' was not found."],
    )
    details: Any = None
    request_id: str | None = None
    timestamp: datetime


class ErrorResponse(BaseModel):
    """Top-level error envelope returned consistently across all endpoints."""

    error: ErrorDetail


class PaginationMeta(BaseModel):
    """Pagination metadata returned by list endpoints."""

    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)


class DatabaseHealth(BaseModel):
    """Database connectivity status inside the health response."""

    status: Literal["connected", "disconnected"]
    latency_ms: float | None = Field(default=None, ge=0)
    error: str | None = None


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    status: Literal["healthy", "degraded"]
    service: str
    version: str
    environment: str
    timestamp: datetime
    database: DatabaseHealth
