"""Add scheduler lifecycle, priority, misfire policy, and occurrence uniqueness.

Revision ID: 0003_scheduler_engine
Revises: 0002_auth_and_audit
Create Date: 2026-12-21 12:30:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_scheduler_engine"
down_revision: str | None = "0002_auth_and_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("schedules", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "status",
                sa.Enum(
                    "active",
                    "paused",
                    "disabled",
                    "completed",
                    "error",
                    name="schedule_status",
                    native_enum=False,
                    length=32,
                ),
                nullable=False,
                server_default="active",
            )
        )
        batch_op.add_column(
            sa.Column(
                "priority",
                sa.Integer(),
                nullable=False,
                server_default="5",
            )
        )
        batch_op.add_column(
            sa.Column(
                "misfire_policy",
                sa.Enum(
                    "skip",
                    "run_once",
                    "catch_up",
                    name="misfire_policy",
                    native_enum=False,
                    length=32,
                ),
                nullable=False,
                server_default="skip",
            )
        )
        batch_op.add_column(
            sa.Column(
                "misfire_grace_seconds",
                sa.Integer(),
                nullable=False,
                server_default="60",
            )
        )
        batch_op.add_column(sa.Column("last_error", sa.Text(), nullable=True))
        batch_op.create_check_constraint(
            "priority_range",
            "priority >= 1 AND priority <= 10",
        )
        batch_op.create_check_constraint(
            "misfire_grace_non_negative",
            "misfire_grace_seconds >= 0",
        )
        batch_op.create_index("ix_schedules_status", ["status"], unique=False)
        batch_op.create_index("ix_schedules_priority", ["priority"], unique=False)
        batch_op.create_index(
            "ix_schedules_due_claim",
            ["status", "is_active", "next_run_at", "priority"],
            unique=False,
        )

    with op.batch_alter_table("job_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("occurrence_id", sa.String(length=255), nullable=True))
        batch_op.create_index("ix_job_runs_occurrence_id", ["occurrence_id"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("job_runs", schema=None) as batch_op:
        batch_op.drop_index("ix_job_runs_occurrence_id")
        batch_op.drop_column("occurrence_id")

    with op.batch_alter_table("schedules", schema=None) as batch_op:
        batch_op.drop_index("ix_schedules_due_claim")
        batch_op.drop_index("ix_schedules_priority")
        batch_op.drop_index("ix_schedules_status")
        batch_op.drop_constraint("misfire_grace_non_negative", type_="check")
        batch_op.drop_constraint("priority_range", type_="check")
        batch_op.drop_column("last_error")
        batch_op.drop_column("misfire_grace_seconds")
        batch_op.drop_column("misfire_policy")
        batch_op.drop_column("priority")
        batch_op.drop_column("status")
