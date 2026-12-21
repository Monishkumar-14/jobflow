"""Schedule ORM model defining when a job should be triggered."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import (
    DEFAULT_PRIORITY,
    MAX_PRIORITY,
    MIN_PRIORITY,
)
from app.db.base import Base, TimestampMixin
from app.models.enums import MisfirePolicy, ScheduleStatus, ScheduleType

if TYPE_CHECKING:
    from app.models.job import Job
    from app.models.job_run import JobRun


class Schedule(TimestampMixin, Base):
    """Represents a one-time, immediate, or recurring cron schedule for a job."""

    __tablename__ = "schedules"
    __table_args__ = (
        CheckConstraint(
            f"priority >= {MIN_PRIORITY} AND priority <= {MAX_PRIORITY}",
            name="priority_range",
        ),
        CheckConstraint("misfire_grace_seconds >= 0", name="misfire_grace_non_negative"),
        Index("ix_schedules_active_next_run", "is_active", "next_run_at"),
        Index(
            "ix_schedules_due_claim",
            "status",
            "is_active",
            "next_run_at",
            "priority",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    schedule_type: Mapped[ScheduleType] = mapped_column(
        Enum(
            ScheduleType,
            name="schedule_type",
            native_enum=False,
            length=32,
            validate_strings=True,
        ),
        nullable=False,
        index=True,
    )
    status: Mapped[ScheduleStatus] = mapped_column(
        Enum(
            ScheduleStatus,
            name="schedule_status",
            native_enum=False,
            length=32,
            validate_strings=True,
        ),
        nullable=False,
        default=ScheduleStatus.ACTIVE,
        index=True,
    )
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=DEFAULT_PRIORITY,
        index=True,
    )
    cron_expression: Mapped[str | None] = mapped_column(String(128), nullable=True)
    run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    misfire_policy: Mapped[MisfirePolicy] = mapped_column(
        Enum(
            MisfirePolicy,
            name="misfire_policy",
            native_enum=False,
            length=32,
            validate_strings=True,
        ),
        nullable=False,
        default=MisfirePolicy.SKIP,
    )
    misfire_grace_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships
    job: Mapped[Job] = relationship(back_populates="schedules")
    runs: Mapped[list[JobRun]] = relationship(back_populates="schedule")

    def __repr__(self) -> str:
        return (
            f"<Schedule id={self.id} job_id={self.job_id} "
            f"type={self.schedule_type.value} status={self.status.value}>"
        )
