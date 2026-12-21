"""ExecutionLog ORM model storing structured logs per job run."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, Enum, ForeignKey, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now
from app.db.types import JSONType
from app.models.enums import LogLevel

if TYPE_CHECKING:
    from app.models.job_run import JobRun


class ExecutionLog(Base):
    """Represents a single structured log entry emitted during a JobRun."""

    __tablename__ = "execution_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    level: Mapped[LogLevel] = mapped_column(
        Enum(LogLevel, name="log_level", native_enum=False, length=16, validate_strings=True),
        nullable=False,
        default=LogLevel.INFO,
        index=True,
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    # Named metadata_json in Python to avoid shadowing SQLAlchemy's Base.metadata attribute.
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONType,
        nullable=False,
        default=dict,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
        index=True,
    )

    # Relationships
    job_run: Mapped[JobRun] = relationship(back_populates="logs")

    def __repr__(self) -> str:
        return f"<ExecutionLog id={self.id} run_id={self.job_run_id} level={self.level.value}>"
