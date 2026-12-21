"""Data access repository for Schedule records with RBAC scoping."""

import uuid
from typing import Any

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.models.enums import ScheduleStatus, ScheduleType
from app.models.job import Job
from app.models.job_access import JobAccess
from app.models.schedule import Schedule


class ScheduleRepository:
    """Encapsulates persistence operations for the Schedule model."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(self, data: dict[str, Any]) -> Schedule:
        schedule = Schedule(**data)
        self._db.add(schedule)
        self._db.commit()
        self._db.refresh(schedule)
        return schedule

    def get_by_id(self, schedule_id: uuid.UUID) -> Schedule | None:
        return self._db.get(Schedule, schedule_id)

    def list_schedules(
        self,
        *,
        limit: int,
        offset: int,
        job_id: uuid.UUID | None = None,
        status: ScheduleStatus | None = None,
        schedule_type: ScheduleType | None = None,
        is_active: bool | None = None,
        owner_id: uuid.UUID | None = None,
        viewer_user_id: uuid.UUID | None = None,
    ) -> tuple[list[Schedule], int]:
        stmt: Select[tuple[Schedule]] = select(Schedule).join(Job, Schedule.job_id == Job.id)
        count_stmt = select(func.count()).select_from(Schedule).join(Job, Schedule.job_id == Job.id)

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
            filters.append(Schedule.job_id == job_id)
        if status is not None:
            filters.append(Schedule.status == status)
        if schedule_type is not None:
            filters.append(Schedule.schedule_type == schedule_type)
        if is_active is not None:
            filters.append(Schedule.is_active == is_active)

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = self._db.scalar(count_stmt) or 0
        items_stmt = (
            stmt.order_by(Schedule.priority.desc(), Schedule.next_run_at.asc())
            .limit(limit)
            .offset(offset)
        )
        items = list(self._db.scalars(items_stmt).all())
        return items, total

    def update(self, schedule: Schedule, updates: dict[str, Any]) -> Schedule:
        for field_name, value in updates.items():
            setattr(schedule, field_name, value)
        self._db.add(schedule)
        self._db.commit()
        self._db.refresh(schedule)
        return schedule

    def delete(self, schedule: Schedule) -> None:
        self._db.delete(schedule)
        self._db.commit()
