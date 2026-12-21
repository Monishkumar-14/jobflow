"""REST API endpoints for managing job schedules and lifecycle transitions."""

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
from app.models.enums import ScheduleStatus, ScheduleType, UserRole
from app.models.user import User
from app.repositories.job_repository import JobRepository
from app.repositories.job_run_repository import JobRunRepository
from app.repositories.schedule_repository import ScheduleRepository
from app.schemas.common import ErrorResponse, PaginationMeta
from app.schemas.schedule import (
    ScheduleCreate,
    ScheduleListResponse,
    ScheduleResponse,
    ScheduleUpdate,
)
from app.services.audit_service import AuditService, ClientContext
from app.services.schedule_service import ScheduleService

router = APIRouter(prefix="/schedules", tags=["Schedules"])


def get_schedule_service(
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
) -> ScheduleService:
    """Dependency provider constructing a ScheduleService bound to the request session."""
    return ScheduleService(
        ScheduleRepository(db),
        JobRepository(db),
        JobRunRepository(db),
        audit_service,
    )


@router.post(
    "",
    response_model=ScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new schedule",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)
def create_schedule(
    payload: ScheduleCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: ScheduleService = Depends(get_schedule_service),
    client_context: ClientContext = Depends(get_client_context),
) -> ScheduleResponse:
    """Create an immediate, one-time, or recurring cron schedule for a job."""
    schedule = service.create_schedule(
        payload,
        current_user=current_user,
        client_context=client_context,
    )
    return ScheduleResponse.model_validate(schedule)


@router.get(
    "",
    response_model=ScheduleListResponse,
    summary="List authorized schedules",
)
def list_schedules(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    job_id: uuid.UUID | None = Query(default=None),
    status_filter: ScheduleStatus | None = Query(default=None, alias="status"),
    schedule_type: ScheduleType | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    service: ScheduleService = Depends(get_schedule_service),
) -> ScheduleListResponse:
    """List schedules visible to the current user, ordered by priority."""
    items, total = service.list_schedules(
        current_user=current_user,
        limit=limit,
        offset=offset,
        job_id=job_id,
        status=status_filter,
        schedule_type=schedule_type,
        is_active=is_active,
    )
    return ScheduleListResponse(
        items=[ScheduleResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Get a schedule by ID",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def get_schedule(
    schedule_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: ScheduleService = Depends(get_schedule_service),
    client_context: ClientContext = Depends(get_client_context),
) -> ScheduleResponse:
    """Retrieve a single authorized schedule by UUID."""
    schedule = service.get_schedule(
        schedule_id,
        current_user=current_user,
        client_context=client_context,
    )
    return ScheduleResponse.model_validate(schedule)


@router.put(
    "/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Update a schedule",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)
def update_schedule(
    schedule_id: uuid.UUID,
    payload: ScheduleUpdate,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: ScheduleService = Depends(get_schedule_service),
    client_context: ClientContext = Depends(get_client_context),
) -> ScheduleResponse:
    """Update cron expression, timezone, priority, or misfire policy for a schedule."""
    schedule = service.update_schedule(
        schedule_id,
        payload,
        current_user=current_user,
        client_context=client_context,
    )
    return ScheduleResponse.model_validate(schedule)


@router.delete(
    "/{schedule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a schedule",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def delete_schedule(
    schedule_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    service: ScheduleService = Depends(get_schedule_service),
    client_context: ClientContext = Depends(get_client_context),
) -> Response:
    """Delete a schedule definition."""
    service.delete_schedule(
        schedule_id,
        current_user=current_user,
        client_context=client_context,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _lifecycle_endpoint(action: str, summary: str):
    def _handler(
        schedule_id: uuid.UUID,
        current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
        service: ScheduleService = Depends(get_schedule_service),
        client_context: ClientContext = Depends(get_client_context),
    ) -> ScheduleResponse:
        schedule = service.transition_lifecycle(
            schedule_id,
            action=action,
            current_user=current_user,
            client_context=client_context,
        )
        return ScheduleResponse.model_validate(schedule)

    _handler.__name__ = f"{action}_schedule"
    router.add_api_route(
        f"/{{schedule_id}}/{action}",
        _handler,
        methods=["POST"],
        response_model=ScheduleResponse,
        summary=summary,
        responses={
            status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
            status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
            status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        },
    )


_lifecycle_endpoint("enable", "Enable a disabled or paused schedule")
_lifecycle_endpoint("disable", "Disable a schedule and clear next_run_at")
_lifecycle_endpoint("pause", "Pause a schedule temporarily")
_lifecycle_endpoint("resume", "Resume a paused schedule")
