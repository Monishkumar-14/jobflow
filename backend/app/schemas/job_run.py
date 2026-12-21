"""Pydantic schemas for JobRun inspection and immediate execution triggers."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.core.constants import MAX_PRIORITY, MIN_PRIORITY
from app.models.enums import PriorityLevel, RunStatus, priority_int_to_level
from app.schemas.common import PaginationMeta


def _normalize_optional_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class TriggerJobRequest(BaseModel):
    """Optional overrides when requesting immediate execution of a job."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    priority_level: PriorityLevel | None = None
    priority: int | None = Field(default=None, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def validate_priority_exclusivity(self) -> "TriggerJobRequest":
        if self.priority is not None and self.priority_level is not None:
            raise ValueError("Provide either 'priority' or 'priority_level', not both.")
        return self


class JobRunResponse(BaseModel):
    """Serialized representation of a JobRun execution record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    schedule_id: uuid.UUID | None
    worker_id: uuid.UUID | None
    status: RunStatus
    attempt: int
    priority: int
    occurrence_id: str | None
    idempotency_key: str | None
    celery_task_id: str | None
    scheduled_for: datetime | None
    queued_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    duration_ms: float | None
    lease_owner_worker_id: uuid.UUID | None
    lease_expires_at: datetime | None
    next_retry_at: datetime | None
    failure_kind: str | None
    last_error_at: datetime | None
    result: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def priority_level(self) -> PriorityLevel:
        return priority_int_to_level(self.priority)

    @field_validator(
        "scheduled_for",
        "queued_at",
        "started_at",
        "completed_at",
        "cancelled_at",
        "lease_expires_at",
        "next_retry_at",
        "last_error_at",
        mode="after",
    )
    @classmethod
    def normalize_optional_timestamps(cls, value: datetime | None) -> datetime | None:
        return _normalize_optional_utc(value)

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def normalize_required_timestamps(cls, value: datetime) -> datetime:
        normalized = _normalize_optional_utc(value)
        assert normalized is not None
        return normalized


class JobRunListResponse(BaseModel):
    """Paginated list of job runs."""

    items: list[JobRunResponse]
    pagination: PaginationMeta
