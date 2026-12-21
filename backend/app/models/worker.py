"""Worker ORM model for distributed worker registration and heartbeats."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, Enum, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now
from app.db.types import JSONType
from app.models.enums import WorkerStatus

if TYPE_CHECKING:
    from app.models.job_run import JobRun


class Worker(Base):
    """Represents a distributed worker node executing JobFlow tasks."""

    __tablename__ = "workers"
    __table_args__ = (
        CheckConstraint("concurrency >= 1", name="concurrency_positive"),
        CheckConstraint("active_tasks >= 0", name="active_tasks_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[WorkerStatus] = mapped_column(
        Enum(
            WorkerStatus,
            name="worker_status",
            native_enum=False,
            length=32,
            validate_strings=True,
        ),
        nullable=False,
        default=WorkerStatus.ONLINE,
        index=True,
    )
    concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    active_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    capabilities: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    queues: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="0.4.0")
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )

    # Relationships
    job_runs: Mapped[list[JobRun]] = relationship(
        back_populates="worker",
        foreign_keys="JobRun.worker_id",
    )

    def __repr__(self) -> str:
        return f"<Worker id={self.id} name={self.name!r} status={self.status.value}>"
