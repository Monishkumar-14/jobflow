"""Data access repository for JobRun records."""

import uuid
from typing import Any

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.models.enums import RunStatus
from app.models.job import Job
from app.models.job_access import JobAccess
from app.models.job_run import JobRun


class JobRunRepository:
    """Encapsulates persistence operations for JobRun records."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(self, data: dict[str, Any], *, enqueue_outbox: bool = False) -> JobRun:
        run = JobRun(**data)
        self._db.add(run)
        if enqueue_outbox:
            from app.workers.dispatcher import enqueue_outbox_event

            self._db.flush()
            enqueue_outbox_event(self._db, job_run=run)
        self._db.commit()
        self._db.refresh(run)
        return run

    def get_by_id(self, run_id: uuid.UUID) -> JobRun | None:
        return self._db.get(JobRun, run_id)

    def get_by_idempotency_key(self, idempotency_key: str) -> JobRun | None:
        stmt = select(JobRun).where(JobRun.idempotency_key == idempotency_key)
        return self._db.scalar(stmt)

    def list_runs(
        self,
        *,
        limit: int,
        offset: int,
        job_id: uuid.UUID | None = None,
        schedule_id: uuid.UUID | None = None,
        status: RunStatus | None = None,
        owner_id: uuid.UUID | None = None,
        viewer_user_id: uuid.UUID | None = None,
    ) -> tuple[list[JobRun], int]:
        stmt: Select[tuple[JobRun]] = select(JobRun).join(Job, JobRun.job_id == Job.id)
        count_stmt = select(func.count()).select_from(JobRun).join(Job, JobRun.job_id == Job.id)

        filters = []
        if owner_id is not None:
            filters.append(Job.owner_id == owner_id)
        elif viewer_user_id is not None:
            grant_exists = exists().where(
                JobAccess.job_id == Job.id,
                JobAccess.user_id == viewer_user_id,
            )
            filters.append((Job.owner_id == viewer_user_id) | grant_exists)

        if job_id is not None:
            filters.append(JobRun.job_id == job_id)
        if schedule_id is not None:
            filters.append(JobRun.schedule_id == schedule_id)
        if status is not None:
            filters.append(JobRun.status == status)

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = self._db.scalar(count_stmt) or 0
        items_stmt = (
            stmt.order_by(JobRun.priority.desc(), JobRun.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list(self._db.scalars(items_stmt).all())
        return items, total
