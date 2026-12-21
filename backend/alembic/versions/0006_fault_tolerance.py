"""Add fault tolerance fields, dead_letter_jobs, and recovery_events.

Revision ID: 0006_fault_tolerance
Revises: 0005_dag_workflows
Create Date: 2026-12-21 13:15:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006_fault_tolerance"
down_revision: str | None = "0005_dag_workflows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("job_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("lease_owner_worker_id", sa.Uuid(as_uuid=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("failure_kind", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_job_runs_lease_owner_worker_id_workers",
            "workers",
            ["lease_owner_worker_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_job_runs_lease_owner_worker_id",
            ["lease_owner_worker_id"],
            unique=False,
        )
        batch_op.create_index("ix_job_runs_lease_expires_at", ["lease_expires_at"], unique=False)
        batch_op.create_index("ix_job_runs_next_retry_at", ["next_retry_at"], unique=False)

    op.create_table(
        "dead_letter_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("failure_kind", sa.String(length=64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("last_worker_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("payload_snapshot", JSON_TYPE, nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "unresolved",
                "requeued",
                "dismissed",
                name="dead_letter_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_id", sa.Uuid(as_uuid=True), nullable=True),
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
            name="fk_dead_letter_jobs_job_run_id_job_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_dead_letter_jobs_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["last_worker_id"],
            ["workers.id"],
            name="fk_dead_letter_jobs_last_worker_id_workers",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_id"],
            ["users.id"],
            name="fk_dead_letter_jobs_resolved_by_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dead_letter_jobs"),
    )
    op.create_index(
        "ix_dead_letter_jobs_job_run_id",
        "dead_letter_jobs",
        ["job_run_id"],
        unique=True,
    )
    op.create_index("ix_dead_letter_jobs_job_id", "dead_letter_jobs", ["job_id"], unique=False)
    op.create_index(
        "ix_dead_letter_jobs_failure_kind",
        "dead_letter_jobs",
        ["failure_kind"],
        unique=False,
    )
    op.create_index("ix_dead_letter_jobs_status", "dead_letter_jobs", ["status"], unique=False)

    op.create_table(
        "recovery_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("job_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("worker_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("metadata", JSON_TYPE, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["job_run_id"],
            ["job_runs.id"],
            name="fk_recovery_events_job_run_id_job_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_recovery_events_worker_id_workers",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_recovery_events"),
    )
    op.create_index(
        "ix_recovery_events_event_type",
        "recovery_events",
        ["event_type"],
        unique=False,
    )
    op.create_index(
        "ix_recovery_events_job_run_id",
        "recovery_events",
        ["job_run_id"],
        unique=False,
    )
    op.create_index("ix_recovery_events_worker_id", "recovery_events", ["worker_id"], unique=False)
    op.create_index(
        "ix_recovery_events_created_at",
        "recovery_events",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_recovery_events_created_at", table_name="recovery_events")
    op.drop_index("ix_recovery_events_worker_id", table_name="recovery_events")
    op.drop_index("ix_recovery_events_job_run_id", table_name="recovery_events")
    op.drop_index("ix_recovery_events_event_type", table_name="recovery_events")
    op.drop_table("recovery_events")

    op.drop_index("ix_dead_letter_jobs_status", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_failure_kind", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_job_id", table_name="dead_letter_jobs")
    op.drop_index("ix_dead_letter_jobs_job_run_id", table_name="dead_letter_jobs")
    op.drop_table("dead_letter_jobs")

    with op.batch_alter_table("job_runs", schema=None) as batch_op:
        batch_op.drop_index("ix_job_runs_next_retry_at")
        batch_op.drop_index("ix_job_runs_lease_expires_at")
        batch_op.drop_index("ix_job_runs_lease_owner_worker_id")
        batch_op.drop_constraint("fk_job_runs_lease_owner_worker_id_workers", type_="foreignkey")
        batch_op.drop_column("last_error_at")
        batch_op.drop_column("failure_kind")
        batch_op.drop_column("next_retry_at")
        batch_op.drop_column("lease_expires_at")
        batch_op.drop_column("lease_owner_worker_id")
