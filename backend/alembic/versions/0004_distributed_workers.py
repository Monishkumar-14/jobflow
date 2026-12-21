"""Add transactional outbox_events, job_run execution metrics, and worker metadata.

Revision ID: 0004_distributed_workers
Revises: 0003_scheduler_engine
Create Date: 2026-12-21 12:45:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_distributed_workers"
down_revision: str | None = "0003_scheduler_engine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("job_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("celery_task_id", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("duration_ms", sa.Float(), nullable=True))
        batch_op.create_index("ix_job_runs_celery_task_id", ["celery_task_id"], unique=False)

    with op.batch_alter_table("workers", schema=None) as batch_op:
        batch_op.add_column(sa.Column("queues", JSON_TYPE, nullable=False, server_default="[]"))
        batch_op.add_column(
            sa.Column("version", sa.String(length=32), nullable=False, server_default="0.4.0")
        )

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("queue_name", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("payload", JSON_TYPE, nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "published",
                "failed",
                name="outbox_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_run_id"],
            ["job_runs.id"],
            name="fk_outbox_events_job_run_id_job_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outbox_events"),
        sa.UniqueConstraint("job_run_id", name="uq_outbox_events_job_run_id"),
    )
    op.create_index("ix_outbox_events_job_run_id", "outbox_events", ["job_run_id"], unique=True)
    op.create_index("ix_outbox_events_status", "outbox_events", ["status"], unique=False)
    op.create_index(
        "ix_outbox_dispatch",
        "outbox_events",
        ["status", "priority", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_dispatch", table_name="outbox_events")
    op.drop_index("ix_outbox_events_status", table_name="outbox_events")
    op.drop_index("ix_outbox_events_job_run_id", table_name="outbox_events")
    op.drop_table("outbox_events")

    with op.batch_alter_table("workers", schema=None) as batch_op:
        batch_op.drop_column("version")
        batch_op.drop_column("queues")

    with op.batch_alter_table("job_runs", schema=None) as batch_op:
        batch_op.drop_index("ix_job_runs_celery_task_id")
        batch_op.drop_column("duration_ms")
        batch_op.drop_column("cancelled_at")
        batch_op.drop_column("queued_at")
        batch_op.drop_column("celery_task_id")
