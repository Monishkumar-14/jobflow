"""Pydantic schemas for worker monitoring and structured execution logs."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, computed_field, field_validator

from app.models.enums import LogLevel, WorkerStatus
from app.schemas.common import PaginationMeta


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class WorkerResponse(BaseModel):
    """Serialized state and heartbeat telemetry for a registered worker node."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    hostname: str
    status: WorkerStatus
    concurrency: int
    active_tasks: int
    capabilities: list[str]
    queues: list[str]
    version: str
    last_heartbeat_at: datetime | None
    registered_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def seconds_since_heartbeat(self) -> float | None:
        if self.last_heartbeat_at is None:
            return None
        delta = datetime.now(UTC) - self.last_heartbeat_at
        return round(max(0.0, delta.total_seconds()), 2)

    @field_validator("last_heartbeat_at", mode="after")
    @classmethod
    def normalize_optional_ts(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)

    @field_validator("registered_at", "updated_at", mode="after")
    @classmethod
    def normalize_required_ts(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized


class WorkerListResponse(BaseModel):
    """Paginated list of registered workers."""

    items: list[WorkerResponse]
    pagination: PaginationMeta


class ExecutionLogResponse(BaseModel):
    """Structured execution log entry attached to a JobRun."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_run_id: uuid.UUID
    level: LogLevel
    message: str
    metadata_json: dict[str, Any]
    created_at: datetime

    @field_validator("created_at", mode="after")
    @classmethod
    def normalize_ts(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized


class ExecutionLogListResponse(BaseModel):
    """Ordered list of execution logs for a JobRun."""

    items: list[ExecutionLogResponse]
    pagination: PaginationMeta
