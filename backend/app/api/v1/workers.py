"""Worker monitoring REST API endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models.enums import WorkerStatus
from app.models.user import User
from app.models.worker import Worker
from app.schemas.common import ErrorResponse, PaginationMeta
from app.schemas.worker import WorkerListResponse, WorkerResponse

router = APIRouter(prefix="/workers", tags=["Workers"])


@router.get(
    "",
    response_model=WorkerListResponse,
    summary="List registered distributed workers and heartbeat status",
)
def list_workers(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    status_filter: WorkerStatus | None = Query(default=None, alias="status"),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkerListResponse:
    """Return registered workers with status, load, queues, and heartbeat freshness."""
    stmt = select(Worker)
    count_stmt = select(func.count()).select_from(Worker)
    if status_filter is not None:
        stmt = stmt.where(Worker.status == status_filter)
        count_stmt = count_stmt.where(Worker.status == status_filter)

    total = db.scalar(count_stmt) or 0
    items = list(db.scalars(stmt.order_by(Worker.name.asc()).limit(limit).offset(offset)).all())
    return WorkerListResponse(
        items=[WorkerResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/{worker_id}",
    response_model=WorkerResponse,
    summary="Get details and heartbeat state for a single worker",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def get_worker(
    worker_id: uuid.UUID,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkerResponse:
    """Fetch telemetry for a single registered distributed worker."""
    worker = db.get(Worker, worker_id)
    if worker is None:
        raise NotFoundError("Worker", worker_id)
    return WorkerResponse.model_validate(worker)
