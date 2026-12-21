"""Pydantic schemas for Job CRUD operations with strict security validation."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_PRIORITY,
    DEFAULT_RETRY_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    FORBIDDEN_PAYLOAD_KEYS,
    MAX_ALLOWED_RETRIES,
    MAX_PAYLOAD_BYTES,
    MAX_PAYLOAD_DEPTH,
    MAX_PRIORITY,
    MAX_RETRY_DELAY_SECONDS,
    MAX_TIMEOUT_SECONDS,
    MIN_PRIORITY,
)
from app.models.enums import JobStatus, JobType
from app.schemas.common import PaginationMeta

_NON_NULLABLE_UPDATE_FIELDS = frozenset(
    {
        "name",
        "job_type",
        "payload",
        "status",
        "priority",
        "max_retries",
        "retry_delay_seconds",
        "timeout_seconds",
        "is_enabled",
    }
)


def _validate_payload_safety(value: dict[str, Any]) -> dict[str, Any]:
    """Ensure job payload stays within size/depth limits and forbids command-execution keys."""

    def _walk(node: Any, depth: int) -> None:
        if depth > MAX_PAYLOAD_DEPTH:
            raise ValueError(f"Payload nesting depth must not exceed {MAX_PAYLOAD_DEPTH}.")
        if isinstance(node, dict):
            for key, item in node.items():
                if not isinstance(key, str):
                    raise ValueError("All payload object keys must be strings.")
                if key.lower() in FORBIDDEN_PAYLOAD_KEYS:
                    raise ValueError(
                        f"Payload key '{key}' is forbidden. "
                        "JobFlow does not execute arbitrary shell commands."
                    )
                _walk(item, depth + 1)
        elif isinstance(node, list):
            for item in node:
                _walk(item, depth + 1)

    _walk(value, depth=1)

    encoded_size = len(json.dumps(value, separators=(",", ":")).encode("utf-8"))
    if encoded_size > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Payload size must not exceed {MAX_PAYLOAD_BYTES} bytes.")

    return value


def _ensure_utc(value: datetime) -> datetime:
    """Normalize naive datetimes (e.g., from SQLite) to UTC-aware datetimes."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class JobCreate(BaseModel):
    """Request body for creating a new job definition."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=150, examples=["daily-sales-report"])
    description: str | None = Field(
        default=None,
        max_length=2000,
        examples=["Generates the daily sales summary report."],
    )
    job_type: JobType = Field(..., examples=[JobType.REPORT_GENERATION])
    payload: dict[str, Any] = Field(
        default_factory=dict,
        examples=[{"report_id": "sales_daily", "format": "csv"}],
    )
    status: JobStatus = Field(default=JobStatus.ACTIVE)
    priority: int = Field(default=DEFAULT_PRIORITY, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    max_retries: int = Field(default=DEFAULT_MAX_RETRIES, ge=0, le=MAX_ALLOWED_RETRIES)
    retry_delay_seconds: int = Field(
        default=DEFAULT_RETRY_DELAY_SECONDS,
        ge=0,
        le=MAX_RETRY_DELAY_SECONDS,
    )
    timeout_seconds: int = Field(
        default=DEFAULT_TIMEOUT_SECONDS,
        ge=1,
        le=MAX_TIMEOUT_SECONDS,
    )
    is_enabled: bool = Field(default=True)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Job name must not be blank.")
        return value

    @field_validator("payload")
    @classmethod
    def validate_payload(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_payload_safety(value)


class JobUpdate(BaseModel):
    """Request body for updating an existing job definition."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    job_type: JobType | None = None
    payload: dict[str, Any] | None = None
    status: JobStatus | None = None
    priority: int | None = Field(default=None, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    max_retries: int | None = Field(default=None, ge=0, le=MAX_ALLOWED_RETRIES)
    retry_delay_seconds: int | None = Field(default=None, ge=0, le=MAX_RETRY_DELAY_SECONDS)
    timeout_seconds: int | None = Field(default=None, ge=1, le=MAX_TIMEOUT_SECONDS)
    is_enabled: bool | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("payload")
    @classmethod
    def validate_payload(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return _validate_payload_safety(value)

    @model_validator(mode="after")
    def reject_null_for_required_fields(self) -> "JobUpdate":
        for field_name in _NON_NULLABLE_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null.")
        return self


class JobResponse(BaseModel):
    """Serialized representation of a Job returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID | None
    name: str
    description: str | None
    job_type: JobType
    payload: dict[str, Any]
    status: JobStatus
    priority: int
    max_retries: int
    retry_delay_seconds: int
    timeout_seconds: int
    is_enabled: bool
    idempotency_key: str | None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def normalize_timestamps(cls, value: datetime) -> datetime:
        return _ensure_utc(value)


class JobListResponse(BaseModel):
    """Paginated list of jobs."""

    items: list[JobResponse]
    pagination: PaginationMeta
