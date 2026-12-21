"""Pydantic schemas for Schedule definitions and lifecycle management."""

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.core.constants import MAX_PRIORITY, MIN_PRIORITY
from app.models.enums import (
    MisfirePolicy,
    PriorityLevel,
    ScheduleStatus,
    ScheduleType,
    priority_int_to_level,
)
from app.scheduler.cron import (
    InvalidCronError,
    InvalidTimezoneError,
    ensure_utc,
    validate_cron_expression,
    validate_timezone,
)
from app.schemas.common import PaginationMeta


def _normalize_optional_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class ScheduleCreate(BaseModel):
    """Request body for creating an immediate, one-time, or cron schedule."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    job_id: uuid.UUID
    schedule_type: ScheduleType
    cron_expression: str | None = Field(default=None, max_length=128, examples=["0 9 * * 1-5"])
    run_at: datetime | None = Field(
        default=None,
        description="Target timestamp for 'once' schedules (converted to UTC).",
    )
    timezone: str = Field(default="UTC", max_length=64, examples=["Asia/Kolkata", "UTC"])
    priority_level: PriorityLevel | None = Field(
        default=None,
        description="Semantic priority (critical/high/medium/low). Cannot combine with priority.",
    )
    priority: int | None = Field(default=None, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    misfire_policy: MisfirePolicy = Field(default=MisfirePolicy.SKIP)
    misfire_grace_seconds: int = Field(default=60, ge=0, le=86_400)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            validate_timezone(value)
        except InvalidTimezoneError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @model_validator(mode="after")
    def validate_schedule_fields(self) -> "ScheduleCreate":
        if self.priority is not None and self.priority_level is not None:
            raise ValueError("Provide either 'priority' or 'priority_level', not both.")

        if self.schedule_type == ScheduleType.CRON:
            if not self.cron_expression:
                raise ValueError("cron_expression is required when schedule_type is 'cron'.")
            if self.run_at is not None:
                raise ValueError("run_at must not be provided when schedule_type is 'cron'.")
            try:
                self.cron_expression = validate_cron_expression(
                    self.cron_expression,
                    self.timezone,
                )
            except InvalidCronError as exc:
                raise ValueError(str(exc)) from exc

        elif self.schedule_type == ScheduleType.ONCE:
            if self.run_at is None:
                raise ValueError("run_at is required when schedule_type is 'once'.")
            if self.cron_expression is not None:
                raise ValueError(
                    "cron_expression must not be provided when schedule_type is 'once'."
                )
            self.run_at = ensure_utc(self.run_at, default_tz=self.timezone)

        else:  # IMMEDIATE
            if self.cron_expression is not None or self.run_at is not None:
                raise ValueError(
                    "cron_expression and run_at must not be provided for 'immediate' schedules."
                )

        return self


class ScheduleUpdate(BaseModel):
    """Request body for updating an existing schedule configuration."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    cron_expression: str | None = Field(default=None, max_length=128)
    run_at: datetime | None = None
    timezone: str | None = Field(default=None, max_length=64)
    priority_level: PriorityLevel | None = None
    priority: int | None = Field(default=None, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    misfire_policy: MisfirePolicy | None = None
    misfire_grace_seconds: int | None = Field(default=None, ge=0, le=86_400)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            validate_timezone(value)
        except InvalidTimezoneError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @model_validator(mode="after")
    def validate_priority_exclusivity(self) -> "ScheduleUpdate":
        if self.priority is not None and self.priority_level is not None:
            raise ValueError("Provide either 'priority' or 'priority_level', not both.")
        return self


class ScheduleResponse(BaseModel):
    """Serialized representation of a Schedule."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    schedule_type: ScheduleType
    status: ScheduleStatus
    priority: int
    cron_expression: str | None
    run_at: datetime | None
    timezone: str
    misfire_policy: MisfirePolicy
    misfire_grace_seconds: int
    is_active: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def priority_level(self) -> PriorityLevel:
        return priority_int_to_level(self.priority)

    @field_validator("run_at", "next_run_at", "last_run_at", mode="after")
    @classmethod
    def normalize_optional_timestamps(cls, value: datetime | None) -> datetime | None:
        return _normalize_optional_utc(value)

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def normalize_required_timestamps(cls, value: datetime) -> datetime:
        normalized = _normalize_optional_utc(value)
        assert normalized is not None
        return normalized


class ScheduleListResponse(BaseModel):
    """Paginated list of schedules."""

    items: list[ScheduleResponse]
    pagination: PaginationMeta
