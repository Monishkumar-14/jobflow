"""REST API endpoints for inspecting, logging, and cancelling JobRun records."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_audit_service,
    get_client_context,
    get_current_user,
    require_roles,
)
from app.core.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.core.exceptions import ConflictError
from app.db.session import get_db
from app.models.enums import AuditStatus, RunStatus, UserRole
from app.models.execution_log import ExecutionLog
from app.models.user import User
from app.recovery.service import record_recovery_event, schedule_manual_retry
from app.repositories.job_repository import JobRepository
from app.repositories.job_run_repository import JobRunRepository
from app.repositories.schedule_repository import ScheduleRepository
from app.schemas.common import ErrorResponse, PaginationMeta
from app.schemas.job_run import JobRunListResponse, JobRunResponse
from app.schemas.worker import ExecutionLogListResponse, ExecutionLogResponse
from app.services.audit_service import AuditService, ClientContext
from app.services.schedule_service import ScheduleService

router = APIRouter(prefix="/job-runs", tags=["Job Runs"])

_CANCELLABLE_STATUSES = frozenset(
    {RunStatus.PENDING, RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.RETRYING}
)
_RETRYABLE_MANUAL_STATUSES = frozenset({RunStatus.FAILED, RunStatus.TIMED_OUT, RunStatus.CANCELLED})


def get_schedule_service(
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
) -> ScheduleService:
    return ScheduleService(
        ScheduleRepository(db),
        JobRepository(db),
        JobRunRepository(db),
        audit_service,
    )


@router.get(
    "",
    response_model=JobRunListResponse,
    summary="List authorized job runs",
)
def list_job_runs(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    job_id: uuid.UUID | None = Query(default=None),
    schedule_id: uuid.UUID | None = Query(default=None),
    status_filter: RunStatus | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    service: ScheduleService = Depends(get_schedule_service),
) -> JobRunListResponse:
    """List job runs ordered by priority descending and creation time descending."""
    items, total = service.list_job_runs(
        current_user=current_user,
        limit=limit,
        offset=offset,
        job_id=job_id,
        schedule_id=schedule_id,
        status=status_filter,
    )
    return JobRunListResponse(
        items=[JobRunResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/{run_id}",
    response_model=JobRunResponse,
    summary="Get a job run by ID",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def get_job_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: ScheduleService = Depends(get_schedule_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobRunResponse:
    """Fetch a single authorized job run record by UUID."""
    run = service.get_job_run(run_id, current_user=current_user, client_context=client_context)
    return JobRunResponse.model_validate(run)


@router.get(
    "/{run_id}/logs",
    response_model=ExecutionLogListResponse,
    summary="Get structured execution logs for a job run",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def get_job_run_logs(
    run_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    service: ScheduleService = Depends(get_schedule_service),
    db: Session = Depends(get_db),
    client_context: ClientContext = Depends(get_client_context),
) -> ExecutionLogListResponse:
    """Return structured execution log entries ordered chronologically."""
    # Enforce RBAC read authorization via parent job ownership/grants.
    service.get_job_run(run_id, current_user=current_user, client_context=client_context)

    count_stmt = (
        select(func.count()).select_from(ExecutionLog).where(ExecutionLog.job_run_id == run_id)
    )
    total = db.scalar(count_stmt) or 0
    stmt = (
        select(ExecutionLog)
        .where(ExecutionLog.job_run_id == run_id)
        .order_by(ExecutionLog.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return ExecutionLogListResponse(
        items=[ExecutionLogResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/{run_id}/cancel",
    response_model=JobRunResponse,
    summary="Cancel a pending, queued, or running job run",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
def cancel_job_run(
    run_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: ScheduleService = Depends(get_schedule_service),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobRunResponse:
    """Transition an active job run to CANCELLED (running tasks stop cooperatively)."""
    run = service.get_job_run(run_id, current_user=current_user, client_context=client_context)
    job = service._get_job_or_404(run.job_id)
    service._ensure_can_manage_job(
        job,
        current_user=current_user,
        operation="job_run.cancel",
        client_context=client_context,
    )

    if run.status not in _CANCELLABLE_STATUSES:
        raise ConflictError(f"Cannot cancel a job run in status '{run.status.value}'.")

    now = datetime.now(UTC)
    run.status = RunStatus.CANCELLED
    run.cancelled_at = now
    run.lease_owner_worker_id = None
    run.lease_expires_at = None
    run.next_retry_at = None
    if run.completed_at is None:
        run.completed_at = now
    db.add(run)
    record_recovery_event(
        db,
        event_type="cancelled",
        job_run_id=run.id,
        attempt=run.attempt,
        reason="Cancelled by user.",
        metadata={"actor_user_id": str(current_user.id)},
    )
    db.commit()
    db.refresh(run)

    audit_service.record(
        action="job_run.cancelled",
        resource_type="job_run",
        resource_id=run.id,
        actor_user_id=current_user.id,
        status=AuditStatus.SUCCESS,
        client_context=client_context,
    )
    return JobRunResponse.model_validate(run)


@router.post(
    "/{run_id}/retry",
    response_model=JobRunResponse,
    summary="Manually retry a failed, timed-out, or cancelled job run",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
def retry_job_run(
    run_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: ScheduleService = Depends(get_schedule_service),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobRunResponse:
    """Requeue a terminally failed, timed-out, or cancelled job run for execution."""
    run = service.get_job_run(run_id, current_user=current_user, client_context=client_context)
    job = service._get_job_or_404(run.job_id)
    service._ensure_can_manage_job(
        job,
        current_user=current_user,
        operation="job_run.retry",
        client_context=client_context,
    )

    if run.status not in _RETRYABLE_MANUAL_STATUSES:
        raise ConflictError(f"Cannot manually retry a job run in status '{run.status.value}'.")

    retried = schedule_manual_retry(db, job_run=run, actor_user_id=current_user.id)
    audit_service.record(
        action="job_run.retried",
        resource_type="job_run",
        resource_id=retried.id,
        actor_user_id=current_user.id,
        status=AuditStatus.SUCCESS,
        client_context=client_context,
        details={"attempt": retried.attempt},
    )
    return JobRunResponse.model_validate(retried)
