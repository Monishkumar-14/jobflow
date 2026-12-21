"""Tests validating Alembic migrations upgrade and downgrade cleanly."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings


def test_alembic_upgrade_and_downgrade(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "migration_test.db"
    db_url = f"sqlite:///{db_file}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    try:
        command.upgrade(alembic_cfg, "head")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        expected_tables = {
            "jobs",
            "schedules",
            "workers",
            "job_runs",
            "execution_logs",
            "users",
            "refresh_tokens",
            "audit_logs",
            "job_access",
            "outbox_events",
            "workflows",
            "workflow_nodes",
            "workflow_dependencies",
            "workflow_runs",
            "workflow_node_runs",
            "dead_letter_jobs",
            "recovery_events",
        }
        assert expected_tables.issubset(tables)
        job_columns = {col["name"] for col in inspector.get_columns("jobs")}
        assert "owner_id" in job_columns
        schedule_columns = {col["name"] for col in inspector.get_columns("schedules")}
        assert {"status", "priority", "misfire_policy", "misfire_grace_seconds", "last_error"} <= (
            schedule_columns
        )
        run_columns = {col["name"] for col in inspector.get_columns("job_runs")}
        assert {"occurrence_id", "celery_task_id", "queued_at", "cancelled_at", "duration_ms"} <= (
            run_columns
        )
        worker_columns = {col["name"] for col in inspector.get_columns("workers")}
        assert {"queues", "version"} <= worker_columns
        engine.dispose()

        command.downgrade(alembic_cfg, "0005_dag_workflows")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        assert "dead_letter_jobs" not in set(inspector.get_table_names())
        engine.dispose()

        command.downgrade(alembic_cfg, "0004_distributed_workers")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        assert "workflows" not in set(inspector.get_table_names())
        engine.dispose()

        command.downgrade(alembic_cfg, "0003_scheduler_engine")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        assert "outbox_events" not in set(inspector.get_table_names())
        engine.dispose()

        command.downgrade(alembic_cfg, "0002_auth_and_audit")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        run_cols_after = {col["name"] for col in inspector.get_columns("job_runs")}
        assert "occurrence_id" not in run_cols_after
        engine.dispose()

        command.downgrade(alembic_cfg, "0001_initial_schema")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        tables_after_step_down = set(inspector.get_table_names())
        assert "users" not in tables_after_step_down
        assert "jobs" in tables_after_step_down
        engine.dispose()

        command.downgrade(alembic_cfg, "base")

        engine = create_engine(db_url)
        inspector = inspect(engine)
        remaining = set(inspector.get_table_names()) - {"alembic_version"}
        assert remaining == set()
        engine.dispose()

        command.upgrade(alembic_cfg, "head")
    finally:
        get_settings.cache_clear()
