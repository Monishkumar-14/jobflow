"""JobAccess ORM model granting explicit read access on a job to Viewer users."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utc_now

if TYPE_CHECKING:
    from app.models.job import Job
    from app.models.user import User


class JobAccess(Base):
    """Associates a user (typically a Viewer) with a job they are authorized to read."""

    __tablename__ = "job_access"
    __table_args__ = (UniqueConstraint("job_id", "user_id", name="uq_job_access_job_user"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    granted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    job: Mapped[Job] = relationship(back_populates="access_grants")
    user: Mapped[User] = relationship(back_populates="job_access_grants", foreign_keys=[user_id])

    def __repr__(self) -> str:
        return f"<JobAccess job_id={self.job_id} user_id={self.user_id}>"
