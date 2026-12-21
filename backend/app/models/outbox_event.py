"""OutboxEvent ORM model ensuring reliable DB-to-broker task publishing."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import DEFAULT_PRIORITY
from app.db.base import Base, TimestampMixin
from app.db.types import JSONType
from app.models.enums import OutboxStatus


class OutboxEvent(TimestampMixin, Base):
    """Transactional outbox record guaranteeing at-least-once broker publishing."""

    __tablename__ = "outbox_events"
    __table_args__ = (Index("ix_outbox_dispatch", "status", "priority", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, default="job_run.dispatch")
    queue_name: Mapped[str] = mapped_column(String(32), nullable=False, default="medium")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_PRIORITY)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[OutboxStatus] = mapped_column(
        Enum(
            OutboxStatus,
            name="outbox_status",
            native_enum=False,
            length=32,
            validate_strings=True,
        ),
        nullable=False,
        default=OutboxStatus.PENDING,
        index=True,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<OutboxEvent id={self.id} run_id={self.job_run_id} "
            f"status={self.status.value} queue={self.queue_name}>"
        )
