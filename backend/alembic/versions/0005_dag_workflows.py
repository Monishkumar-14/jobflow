"""Add DAG workflow tables: workflows, nodes, dependencies, workflow_runs, node_runs.

Revision ID: 0005_dag_workflows
Revises: 0004_distributed_workers
Create Date: 2026-12-21 13:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_dag_workflows"
down_revision: str | None = "0004_distributed_workers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("cron_expression", sa.String(length=128), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
        sa.CheckConstraint(
            "priority >= 1 AND priority <= 10",
            name="ck_workflows_priority_range",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name="fk_workflows_owner_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflows"),
        sa.UniqueConstraint("owner_id", "name", name="uq_workflows_owner_id_name"),
    )
    op.create_index("ix_workflows_owner_id", "workflows", ["owner_id"], unique=False)
    op.create_index("ix_workflows_name", "workflows", ["name"], unique=False)
    op.create_index("ix_workflows_is_active", "workflows", ["is_active"], unique=False)
    op.create_index("ix_workflows_next_run_at", "workflows", ["next_run_at"], unique=False)
    op.create_index(
        "ix_workflows_due_schedule",
        "workflows",
        ["is_active", "next_run_at"],
        unique=False,
    )

    op.create_table(
        "workflow_nodes",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("node_key", sa.String(length=100), nullable=False),
        sa.Column("label", sa.String(length=150), nullable=False),
        sa.Column("position_x", sa.Float(), nullable=False),
        sa.Column("position_y", sa.Float(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=True),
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
            ["workflow_id"],
            ["workflows.id"],
            name="fk_workflow_nodes_workflow_id_workflows",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_workflow_nodes_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_nodes"),
        sa.UniqueConstraint("workflow_id", "node_key", name="uq_workflow_nodes_workflow_key"),
    )
    op.create_index(
        "ix_workflow_nodes_workflow_id",
        "workflow_nodes",
        ["workflow_id"],
        unique=False,
    )
    op.create_index("ix_workflow_nodes_job_id", "workflow_nodes", ["job_id"], unique=False)

    op.create_table(
        "workflow_dependencies",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("parent_node_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("child_node_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.CheckConstraint(
            "parent_node_id != child_node_id",
            name="ck_workflow_dependencies_no_self_loop",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name="fk_workflow_dependencies_workflow_id_workflows",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_node_id"],
            ["workflow_nodes.id"],
            name="fk_workflow_dependencies_parent_node_id_workflow_nodes",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["child_node_id"],
            ["workflow_nodes.id"],
            name="fk_workflow_dependencies_child_node_id_workflow_nodes",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_dependencies"),
        sa.UniqueConstraint("parent_node_id", "child_node_id", name="uq_workflow_dep_edge"),
    )
    op.create_index(
        "ix_workflow_dependencies_workflow_id",
        "workflow_dependencies",
        ["workflow_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_dependencies_parent_node_id",
        "workflow_dependencies",
        ["parent_node_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_dependencies_child_node_id",
        "workflow_dependencies",
        ["child_node_id"],
        unique=False,
    )

    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trigger_type", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "running",
                "completed",
                "failed",
                "cancelled",
                name="workflow_run_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("occurrence_id", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
            ["workflow_id"],
            ["workflows.id"],
            name="fk_workflow_runs_workflow_id_workflows",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_runs"),
        sa.UniqueConstraint("idempotency_key", name="uq_workflow_runs_idempotency_key"),
    )
    op.create_index(
        "ix_workflow_runs_workflow_id",
        "workflow_runs",
        ["workflow_id"],
        unique=False,
    )
    op.create_index("ix_workflow_runs_status", "workflow_runs", ["status"], unique=False)
    op.create_index(
        "ix_workflow_runs_occurrence_id",
        "workflow_runs",
        ["occurrence_id"],
        unique=True,
    )

    op.create_table(
        "workflow_node_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_node_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "queued",
                "running",
                "completed",
                "failed",
                "blocked",
                "skipped",
                "cancelled",
                name="workflow_node_run_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("dispatch_key", sa.String(length=255), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["workflow_run_id"],
            ["workflow_runs.id"],
            name="fk_workflow_node_runs_workflow_run_id_workflow_runs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_node_id"],
            ["workflow_nodes.id"],
            name="fk_workflow_node_runs_workflow_node_id_workflow_nodes",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_workflow_node_runs_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_run_id"],
            ["job_runs.id"],
            name="fk_workflow_node_runs_job_run_id_job_runs",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_node_runs"),
        sa.UniqueConstraint(
            "workflow_run_id",
            "workflow_node_id",
            name="uq_workflow_node_runs_run_node",
        ),
        sa.UniqueConstraint("dispatch_key", name="uq_workflow_node_runs_dispatch_key"),
    )
    op.create_index(
        "ix_workflow_node_runs_workflow_run_id",
        "workflow_node_runs",
        ["workflow_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_node_runs_workflow_node_id",
        "workflow_node_runs",
        ["workflow_node_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_node_runs_job_run_id",
        "workflow_node_runs",
        ["job_run_id"],
        unique=True,
    )
    op.create_index(
        "ix_workflow_node_runs_status",
        "workflow_node_runs",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_node_runs_status", table_name="workflow_node_runs")
    op.drop_index("ix_workflow_node_runs_job_run_id", table_name="workflow_node_runs")
    op.drop_index("ix_workflow_node_runs_workflow_node_id", table_name="workflow_node_runs")
    op.drop_index("ix_workflow_node_runs_workflow_run_id", table_name="workflow_node_runs")
    op.drop_table("workflow_node_runs")

    op.drop_index("ix_workflow_runs_occurrence_id", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_status", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_workflow_id", table_name="workflow_runs")
    op.drop_table("workflow_runs")

    op.drop_index("ix_workflow_dependencies_child_node_id", table_name="workflow_dependencies")
    op.drop_index("ix_workflow_dependencies_parent_node_id", table_name="workflow_dependencies")
    op.drop_index("ix_workflow_dependencies_workflow_id", table_name="workflow_dependencies")
    op.drop_table("workflow_dependencies")

    op.drop_index("ix_workflow_nodes_job_id", table_name="workflow_nodes")
    op.drop_index("ix_workflow_nodes_workflow_id", table_name="workflow_nodes")
    op.drop_table("workflow_nodes")

    op.drop_index("ix_workflows_due_schedule", table_name="workflows")
    op.drop_index("ix_workflows_next_run_at", table_name="workflows")
    op.drop_index("ix_workflows_is_active", table_name="workflows")
    op.drop_index("ix_workflows_name", table_name="workflows")
    op.drop_index("ix_workflows_owner_id", table_name="workflows")
    op.drop_table("workflows")
