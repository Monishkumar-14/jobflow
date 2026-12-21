"""REST API endpoints for dead-letter jobs and recovery/retry event history."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_audit_service,
    get_client_context,
    get_current_user,
    require_roles,
)
from app.core.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.db.session import get_db
from app.models.enums import AuditStatus, DeadLetterStatus, UserRole
from app.models.job import Job
from app.models.job_access import JobAccess
from app.models.job_run import JobRun
from app.models.recovery import DeadLetterJob, RecoveryEvent
from app.models.user import User
from app.recovery.service import schedule_manual_retry
from app.schemas.common import ErrorResponse, PaginationMeta
from app.schemas.job_run import JobRunResponse
from app.schemas.recovery import (
    DeadLetterJobListResponse,
    DeadLetterJobResponse,
    RecoveryEventListResponse,
    RecoveryEventResponse,
)
from app.services.audit_service import AuditService, ClientContext

router = APIRouter(tags=["Recovery & Dead-Letter Queue"])


@router.get(
    "/dead-letter-jobs",
    response_model=DeadLetterJobListResponse,
    summary="List dead-lettered failed job runs",
)
def list_dead_letter_jobs(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    status_filter: DeadLetterStatus | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DeadLetterJobListResponse:
    stmt = select(DeadLetterJob).join(Job, DeadLetterJob.job_id == Job.id)
    count_stmt = (
        select(func.count()).select_from(DeadLetterJob).join(Job, DeadLetterJob.job_id == Job.id)
    )
    if current_user.role == UserRole.DEVELOPER:
        stmt = stmt.where(Job.owner_id == current_user.id)
        count_stmt = count_stmt.where(Job.owner_id == current_user.id)
    elif current_user.role == UserRole.VIEWER:
        grant_exists = exists().where(
            JobAccess.job_id == Job.id,
            JobAccess.user_id == current_user.id,
        )
        allowed = (Job.owner_id == current_user.id) | grant_exists
        stmt = stmt.where(allowed)
        count_stmt = count_stmt.where(allowed)
    if status_filter is not None:
        stmt = stmt.where(DeadLetterJob.status == status_filter)
        count_stmt = count_stmt.where(DeadLetterJob.status == status_filter)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(stmt.order_by(DeadLetterJob.created_at.desc()).limit(limit).offset(offset)).all()
    )
    return DeadLetterJobListResponse(
        items=[DeadLetterJobResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.post(
    "/dead-letter-jobs/{dlq_id}/retry",
    response_model=JobRunResponse,
    summary="Requeue a dead-lettered job run for execution",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
def retry_dead_letter_job(
    dlq_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobRunResponse:
    dlq = db.scalar(select(DeadLetterJob).where(DeadLetterJob.id == dlq_id).with_for_update())
    if dlq is None:
        raise NotFoundError("DeadLetterJob", dlq_id)

    job = db.get(Job, dlq.job_id)
    if job is None:
        raise NotFoundError("Job", dlq.job_id)
    if current_user.role != UserRole.ADMIN and job.owner_id != current_user.id:
        raise ForbiddenError("You do not have permission to retry this dead-letter job.")

    if dlq.status == DeadLetterStatus.REQUEUED:
        raise ConflictError("This dead-letter job has already been requeued.")

    run = db.get(JobRun, dlq.job_run_id)
    if run is None:
        raise NotFoundError("JobRun", dlq.job_run_id)

    retried = schedule_manual_retry(db, job_run=run, actor_user_id=current_user.id)
    audit_service.record(
        action="dead_letter.retried",
        resource_type="dead_letter_job",
        resource_id=dlq.id,
        actor_user_id=current_user.id,
        status=AuditStatus.SUCCESS,
        client_context=client_context,
        details={"job_run_id": str(retried.id), "attempt": retried.attempt},
    )
    return JobRunResponse.model_validate(retried)


@router.get(
    "/recovery-events",
    response_model=RecoveryEventListResponse,
    summary="List recorded retry, crash-recovery, dead-letter, and duplicate events",
)
def list_recovery_events(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None, max_length=64),
    job_run_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecoveryEventListResponse:
    stmt = select(RecoveryEvent)
    count_stmt = select(func.count()).select_from(RecoveryEvent)

    if current_user.role == UserRole.DEVELOPER:
        owned_run_ids = (
            select(JobRun.id)
            .join(Job, JobRun.job_id == Job.id)
            .where(Job.owner_id == current_user.id)
        )
        stmt = stmt.where(RecoveryEvent.job_run_id.in_(owned_run_ids))
        count_stmt = count_stmt.where(RecoveryEvent.job_run_id.in_(owned_run_ids))
    elif current_user.role == UserRole.VIEWER:
        grant_exists = exists().where(
            JobAccess.job_id == Job.id,
            JobAccess.user_id == current_user.id,
        )
        accessible_run_ids = (
            select(JobRun.id)
            .join(Job, JobRun.job_id == Job.id)
            .where((Job.owner_id == current_user.id) | grant_exists)
        )
        stmt = stmt.where(RecoveryEvent.job_run_id.in_(accessible_run_ids))
        count_stmt = count_stmt.where(RecoveryEvent.job_run_id.in_(accessible_run_ids))

    if event_type is not None:
        stmt = stmt.where(RecoveryEvent.event_type == event_type)
        count_stmt = count_stmt.where(RecoveryEvent.event_type == event_type)
    if job_run_id is not None:
        stmt = stmt.where(RecoveryEvent.job_run_id == job_run_id)
        count_stmt = count_stmt.where(RecoveryEvent.job_run_id == job_run_id)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(stmt.order_by(RecoveryEvent.created_at.desc()).limit(limit).offset(offset)).all()
    )
    return RecoveryEventListResponse(
        items=[RecoveryEventResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )
