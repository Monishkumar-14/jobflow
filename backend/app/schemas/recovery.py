"""Pydantic schemas for dead-letter jobs and recovery event history."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import DeadLetterStatus
from app.schemas.common import PaginationMeta


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class DeadLetterJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_run_id: uuid.UUID
    job_id: uuid.UUID
    failure_kind: str
    attempts: int
    error_message: str | None
    last_worker_id: uuid.UUID | None
    payload_snapshot: dict[str, Any]
    status: DeadLetterStatus
    resolved_at: datetime | None
    resolved_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    @field_validator("resolved_at", mode="after")
    @classmethod
    def normalize_opt(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def normalize_req(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized


class DeadLetterJobListResponse(BaseModel):
    items: list[DeadLetterJobResponse]
    pagination: PaginationMeta


class RecoveryEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    job_run_id: uuid.UUID | None
    worker_id: uuid.UUID | None
    attempt: int | None
    reason: str | None
    metadata_json: dict[str, Any]
    created_at: datetime

    @field_validator("created_at", mode="after")
    @classmethod
    def normalize_req(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized


class RecoveryEventListResponse(BaseModel):
    items: list[RecoveryEventResponse]
    pagination: PaginationMeta
