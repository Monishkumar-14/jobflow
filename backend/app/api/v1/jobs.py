"""Protected REST API endpoints for managing Job definitions."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_audit_service,
    get_client_context,
    get_current_user,
    require_roles,
)
from app.core.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.db.session import get_db
from app.models.enums import JobStatus, JobType, UserRole
from app.models.user import User
from app.repositories.job_repository import JobRepository
from app.repositories.job_run_repository import JobRunRepository
from app.repositories.schedule_repository import ScheduleRepository
from app.schemas.common import ErrorResponse, PaginationMeta
from app.schemas.job import JobCreate, JobListResponse, JobResponse, JobUpdate
from app.schemas.job_run import JobRunResponse, TriggerJobRequest
from app.services.audit_service import AuditService, ClientContext
from app.services.job_service import JobService
from app.services.schedule_service import ScheduleService

router = APIRouter(prefix="/jobs", tags=["Jobs"])


def get_job_service(
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
) -> JobService:
    """Dependency provider constructing a JobService bound to the request session."""
    return JobService(JobRepository(db), audit_service)


@router.post(
    "",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new job",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse, "description": "Unauthorized."},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse, "description": "Forbidden."},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse, "description": "Duplicate job."},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": ErrorResponse,
            "description": "Validation error.",
        },
    },
)
def create_job(
    payload: JobCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: JobService = Depends(get_job_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobResponse:
    """Register a new allowlisted job definition owned by the authenticated user."""
    job = service.create_job(payload, current_user=current_user, client_context=client_context)
    return JobResponse.model_validate(job)


@router.get(
    "",
    response_model=JobListResponse,
    summary="List authorized jobs",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse, "description": "Unauthorized."},
    },
)
def list_jobs(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    status_filter: JobStatus | None = Query(default=None, alias="status"),
    job_type: JobType | None = Query(default=None),
    is_enabled: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=150),
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
) -> JobListResponse:
    """Return paginated jobs visible to the authenticated user based on role and grants."""
    items, total = service.list_jobs(
        current_user=current_user,
        limit=limit,
        offset=offset,
        status=status_filter,
        job_type=job_type,
        is_enabled=is_enabled,
        search=search,
    )
    return JobListResponse(
        items=[JobResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/{job_id}",
    response_model=JobResponse,
    summary="Get a job by ID",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse, "description": "Unauthorized."},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse, "description": "Forbidden."},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Job not found."},
    },
)
def get_job(
    job_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: JobService = Depends(get_job_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobResponse:
    """Fetch a single authorized job definition by its UUID."""
    job = service.get_job(job_id, current_user=current_user, client_context=client_context)
    return JobResponse.model_validate(job)


@router.put(
    "/{job_id}",
    response_model=JobResponse,
    summary="Update a job by ID",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse, "description": "Unauthorized."},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse, "description": "Forbidden."},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Job not found."},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse, "description": "Duplicate job."},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": ErrorResponse,
            "description": "Validation error.",
        },
    },
)
def update_job(
    job_id: uuid.UUID,
    payload: JobUpdate,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: JobService = Depends(get_job_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobResponse:
    """Update an existing job owned by the developer, or any job if admin."""
    job = service.update_job(
        job_id,
        payload,
        current_user=current_user,
        client_context=client_context,
    )
    return JobResponse.model_validate(job)


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a job by ID",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse, "description": "Unauthorized."},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse, "description": "Forbidden."},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Job not found."},
    },
)
def delete_job(
    job_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: JobService = Depends(get_job_service),
    client_context: ClientContext = Depends(get_client_context),
) -> Response:
    """Permanently delete a job owned by the developer, or any job if admin."""
    service.delete_job(job_id, current_user=current_user, client_context=client_context)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{job_id}/trigger",
    response_model=JobRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Request immediate execution of a job",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse, "description": "Unauthorized."},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse, "description": "Forbidden."},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Job not found."},
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Job disabled or duplicate idempotency key.",
        },
    },
)
def trigger_job(
    job_id: uuid.UUID,
    payload: TriggerJobRequest | None = None,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> JobRunResponse:
    """Queue a PENDING JobRun immediately without requiring a recurring schedule."""
    schedule_service = ScheduleService(
        ScheduleRepository(db),
        JobRepository(db),
        JobRunRepository(db),
        audit_service,
    )
    run = schedule_service.trigger_job_immediately(
        job_id,
        payload,
        current_user=current_user,
        client_context=client_context,
    )
    return JobRunResponse.model_validate(run)
