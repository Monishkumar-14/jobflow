"""Initial JobFlow schema: jobs, schedules, workers, job_runs, execution_logs.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-21 12:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "job_type",
            sa.Enum(
                "http_request",
                "data_sync",
                "email_notification",
                "report_generation",
                "cache_cleanup",
                "health_ping",
                "noop",
                name="job_type",
                native_enum=False,
                length=50,
            ),
            nullable=False,
        ),
        sa.Column("payload", JSON_TYPE, nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "paused",
                "archived",
                name="job_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("retry_delay_seconds", sa.Integer(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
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
        sa.CheckConstraint("priority >= 1 AND priority <= 10", name="ck_jobs_priority_range"),
        sa.CheckConstraint("max_retries >= 0", name="ck_jobs_max_retries_non_negative"),
        sa.CheckConstraint(
            "retry_delay_seconds >= 0",
            name="ck_jobs_retry_delay_non_negative",
        ),
        sa.CheckConstraint("timeout_seconds > 0", name="ck_jobs_timeout_positive"),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.UniqueConstraint("idempotency_key", name="uq_jobs_idempotency_key"),
    )
    op.create_index("ix_jobs_name", "jobs", ["name"], unique=True)
    op.create_index("ix_jobs_job_type", "jobs", ["job_type"], unique=False)
    op.create_index("ix_jobs_status", "jobs", ["status"], unique=False)
    op.create_index("ix_jobs_priority", "jobs", ["priority"], unique=False)
    op.create_index("ix_jobs_is_enabled", "jobs", ["is_enabled"], unique=False)

    op.create_table(
        "workers",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "online",
                "offline",
                "busy",
                "draining",
                name="worker_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("active_tasks", sa.Integer(), nullable=False),
        sa.Column("capabilities", JSON_TYPE, nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "registered_at",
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
        sa.CheckConstraint("concurrency >= 1", name="ck_workers_concurrency_positive"),
        sa.CheckConstraint("active_tasks >= 0", name="ck_workers_active_tasks_non_negative"),
        sa.PrimaryKeyConstraint("id", name="pk_workers"),
    )
    op.create_index("ix_workers_name", "workers", ["name"], unique=True)
    op.create_index("ix_workers_status", "workers", ["status"], unique=False)
    op.create_index("ix_workers_last_heartbeat_at", "workers", ["last_heartbeat_at"], unique=False)

    op.create_table(
        "schedules",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "schedule_type",
            sa.Enum(
                "immediate",
                "once",
                "cron",
                name="schedule_type",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("cron_expression", sa.String(length=128), nullable=True),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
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
            ["job_id"],
            ["jobs.id"],
            name="fk_schedules_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_schedules"),
    )
    op.create_index("ix_schedules_job_id", "schedules", ["job_id"], unique=False)
    op.create_index("ix_schedules_schedule_type", "schedules", ["schedule_type"], unique=False)
    op.create_index("ix_schedules_is_active", "schedules", ["is_active"], unique=False)
    op.create_index("ix_schedules_next_run_at", "schedules", ["next_run_at"], unique=False)
    op.create_index(
        "ix_schedules_active_next_run",
        "schedules",
        ["is_active", "next_run_at"],
        unique=False,
    )

    op.create_table(
        "job_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("schedule_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("worker_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "queued",
                "running",
                "succeeded",
                "failed",
                "retrying",
                "cancelled",
                "timed_out",
                name="run_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", JSON_TYPE, nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
        sa.CheckConstraint("attempt >= 1", name="ck_job_runs_attempt_positive"),
        sa.CheckConstraint("priority >= 1 AND priority <= 10", name="ck_job_runs_priority_range"),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_runs_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["schedule_id"],
            ["schedules.id"],
            name="fk_job_runs_schedule_id_schedules",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["worker_id"],
            ["workers.id"],
            name="fk_job_runs_worker_id_workers",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_runs"),
        sa.UniqueConstraint("idempotency_key", name="uq_job_runs_idempotency_key"),
    )
    op.create_index("ix_job_runs_job_id", "job_runs", ["job_id"], unique=False)
    op.create_index("ix_job_runs_schedule_id", "job_runs", ["schedule_id"], unique=False)
    op.create_index("ix_job_runs_worker_id", "job_runs", ["worker_id"], unique=False)
    op.create_index("ix_job_runs_status", "job_runs", ["status"], unique=False)
    op.create_index(
        "ix_job_runs_dispatch",
        "job_runs",
        ["status", "priority", "created_at"],
        unique=False,
    )

    op.create_table(
        "execution_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "level",
            sa.Enum(
                "debug",
                "info",
                "warning",
                "error",
                "critical",
                name="log_level",
                native_enum=False,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("message", sa.Text(), nullable=False),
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
            name="fk_execution_logs_job_run_id_job_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_execution_logs"),
    )
    op.create_index(
        "ix_execution_logs_job_run_id",
        "execution_logs",
        ["job_run_id"],
        unique=False,
    )
    op.create_index("ix_execution_logs_level", "execution_logs", ["level"], unique=False)
    op.create_index("ix_execution_logs_created_at", "execution_logs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_execution_logs_created_at", table_name="execution_logs")
    op.drop_index("ix_execution_logs_level", table_name="execution_logs")
    op.drop_index("ix_execution_logs_job_run_id", table_name="execution_logs")
    op.drop_table("execution_logs")

    op.drop_index("ix_job_runs_dispatch", table_name="job_runs")
    op.drop_index("ix_job_runs_status", table_name="job_runs")
    op.drop_index("ix_job_runs_worker_id", table_name="job_runs")
    op.drop_index("ix_job_runs_schedule_id", table_name="job_runs")
    op.drop_index("ix_job_runs_job_id", table_name="job_runs")
    op.drop_table("job_runs")

    op.drop_index("ix_schedules_active_next_run", table_name="schedules")
    op.drop_index("ix_schedules_next_run_at", table_name="schedules")
    op.drop_index("ix_schedules_is_active", table_name="schedules")
    op.drop_index("ix_schedules_schedule_type", table_name="schedules")
    op.drop_index("ix_schedules_job_id", table_name="schedules")
    op.drop_table("schedules")

    op.drop_index("ix_workers_last_heartbeat_at", table_name="workers")
    op.drop_index("ix_workers_status", table_name="workers")
    op.drop_index("ix_workers_name", table_name="workers")
    op.drop_table("workers")

    op.drop_index("ix_jobs_is_enabled", table_name="jobs")
    op.drop_index("ix_jobs_priority", table_name="jobs")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_index("ix_jobs_job_type", table_name="jobs")
    op.drop_index("ix_jobs_name", table_name="jobs")
    op.drop_table("jobs")
