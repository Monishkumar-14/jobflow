"""Pydantic schemas for DAG workflows, React Flow graph payloads, and run tracking."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import DEFAULT_PRIORITY, MAX_PRIORITY, MIN_PRIORITY
from app.models.enums import WorkflowNodeRunStatus, WorkflowRunStatus
from app.scheduler.cron import (
    InvalidCronError,
    InvalidTimezoneError,
    validate_cron_expression,
    validate_timezone,
)
from app.schemas.common import PaginationMeta


def _ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class WorkflowNodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    node_key: str = Field(..., min_length=1, max_length=100, examples=["extract_sales"])
    job_id: uuid.UUID
    label: str | None = Field(default=None, max_length=150)
    position_x: float | None = None
    position_y: float | None = None
    priority: int | None = Field(default=None, ge=MIN_PRIORITY, le=MAX_PRIORITY)


class WorkflowDependencyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    parent_node_key: str = Field(..., min_length=1, max_length=100)
    child_node_key: str = Field(..., min_length=1, max_length=100)


class WorkflowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=150, examples=["nightly-etl-pipeline"])
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True
    priority: int = Field(default=DEFAULT_PRIORITY, ge=MIN_PRIORITY, le=MAX_PRIORITY)
    cron_expression: str | None = Field(default=None, max_length=128)
    timezone: str = Field(default="UTC", max_length=64)
    nodes: list[WorkflowNodeCreate] = Field(default_factory=list)
    dependencies: list[WorkflowDependencyCreate] = Field(default_factory=list)

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            validate_timezone(value)
        except InvalidTimezoneError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @model_validator(mode="after")
    def validate_schedule(self) -> "WorkflowCreate":
        if self.cron_expression is not None:
            try:
                self.cron_expression = validate_cron_expression(
                    self.cron_expression,
                    self.timezone,
                )
            except InvalidCronError as exc:
                raise ValueError(str(exc)) from exc
        return self


class TriggerWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    idempotency_key: str | None = Field(default=None, min_length=1, max_length=255)


class ReactFlowPosition(BaseModel):
    x: float
    y: float


class ReactFlowNode(BaseModel):
    """Node structure directly compatible with React Flow (@xyflow/react)."""

    id: str
    type: str = "jobNode"
    position: ReactFlowPosition
    data: dict[str, Any]


class ReactFlowEdge(BaseModel):
    """Edge structure directly compatible with React Flow (@xyflow/react)."""

    id: str
    source: str
    target: str
    animated: bool = False


class ReactFlowGraph(BaseModel):
    nodes: list[ReactFlowNode]
    edges: list[ReactFlowEdge]


class WorkflowSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID | None
    name: str
    description: str | None
    is_active: bool
    priority: int
    cron_expression: str | None
    timezone: str
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @field_validator("next_run_at", "last_run_at", mode="after")
    @classmethod
    def normalize_optional_ts(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def normalize_required_ts(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized


class WorkflowDetailResponse(WorkflowSummaryResponse):
    topological_order: list[str]
    execution_levels: list[list[str]]
    graph: ReactFlowGraph


class WorkflowListResponse(BaseModel):
    items: list[WorkflowSummaryResponse]
    pagination: PaginationMeta


class WorkflowNodeRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_node_id: uuid.UUID
    node_key: str
    job_id: uuid.UUID
    job_run_id: uuid.UUID | None
    status: WorkflowNodeRunStatus
    dispatch_key: str | None
    started_at: datetime | None
    completed_at: datetime | None
    error_message: str | None

    @field_validator("started_at", "completed_at", mode="after")
    @classmethod
    def normalize_ts(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)


class WorkflowRunSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: uuid.UUID
    trigger_type: str
    status: WorkflowRunStatus
    occurrence_id: str | None
    idempotency_key: str | None
    scheduled_for: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime

    @field_validator("scheduled_for", "started_at", "completed_at", mode="after")
    @classmethod
    def normalize_opt(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)

    @field_validator("created_at", mode="after")
    @classmethod
    def normalize_req(cls, value: datetime) -> datetime:
        normalized = _ensure_utc(value)
        assert normalized is not None
        return normalized


class WorkflowRunDetailResponse(WorkflowRunSummaryResponse):
    node_runs: list[WorkflowNodeRunResponse]
    graph: ReactFlowGraph


class WorkflowRunListResponse(BaseModel):
    items: list[WorkflowRunSummaryResponse]
    pagination: PaginationMeta
