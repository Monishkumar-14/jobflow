"""Data access repository for Job records with ownership and Viewer access scoping."""

import uuid
from typing import Any

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.models.enums import JobStatus, JobType
from app.models.job import Job
from app.models.job_access import JobAccess


class JobRepository:
    """Encapsulates persistence operations for the Job model."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(self, data: dict[str, Any]) -> Job:
        job = Job(**data)
        self._db.add(job)
        self._db.commit()
        self._db.refresh(job)
        return job

    def get_by_id(self, job_id: uuid.UUID) -> Job | None:
        return self._db.get(Job, job_id)

    def get_by_name_for_owner(self, owner_id: uuid.UUID | None, name: str) -> Job | None:
        stmt = select(Job).where(Job.owner_id == owner_id, Job.name == name)
        return self._db.scalar(stmt)

    def get_by_idempotency_key(self, idempotency_key: str) -> Job | None:
        stmt = select(Job).where(Job.idempotency_key == idempotency_key)
        return self._db.scalar(stmt)

    def has_viewer_access(self, job_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        stmt = select(exists().where(JobAccess.job_id == job_id, JobAccess.user_id == user_id))
        return bool(self._db.scalar(stmt))

    def list_jobs(
        self,
        *,
        limit: int,
        offset: int,
        status: JobStatus | None = None,
        job_type: JobType | None = None,
        is_enabled: bool | None = None,
        search: str | None = None,
        owner_id: uuid.UUID | None = None,
        viewer_user_id: uuid.UUID | None = None,
    ) -> tuple[list[Job], int]:
        stmt: Select[tuple[Job]] = select(Job)
        count_stmt = select(func.count()).select_from(Job)

        filters = []
        if owner_id is not None:
            filters.append(Job.owner_id == owner_id)
        elif viewer_user_id is not None:
            grant_exists = exists().where(
                JobAccess.job_id == Job.id,
                JobAccess.user_id == viewer_user_id,
            )
            filters.append((Job.owner_id == viewer_user_id) | grant_exists)

        if status is not None:
            filters.append(Job.status == status)
        if job_type is not None:
            filters.append(Job.job_type == job_type)
        if is_enabled is not None:
            filters.append(Job.is_enabled == is_enabled)
        if search:
            pattern = f"%{search.strip()}%"
            filters.append(Job.name.ilike(pattern) | Job.description.ilike(pattern))

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = self._db.scalar(count_stmt) or 0
        items_stmt = (
            stmt.order_by(Job.priority.desc(), Job.created_at.desc()).limit(limit).offset(offset)
        )
        items = list(self._db.scalars(items_stmt).all())
        return items, total

    def update(self, job: Job, updates: dict[str, Any]) -> Job:
        for field_name, value in updates.items():
            setattr(job, field_name, value)
        self._db.add(job)
        self._db.commit()
        self._db.refresh(job)
        return job

    def delete(self, job: Job) -> None:
        self._db.delete(job)
        self._db.commit()
