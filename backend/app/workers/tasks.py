"""Celery task definitions executing allowlisted JobFlow job runs."""

import uuid
from datetime import UTC, datetime
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.enums import LogLevel, RunStatus
from app.models.execution_log import ExecutionLog
from app.models.job_run import JobRun
from app.workers.celery_app import celery_app, get_runtime_worker_id
from app.workers.executor import execute_job_run


@celery_app.task(
    bind=True,
    name="jobflow.execute_job_run",
    acks_late=True,
    reject_on_worker_lost=True,
)
def execute_job_run_task(self: Any, job_run_id: str) -> dict[str, Any]:
    """Execute a single scheduled or triggered JobRun inside a distributed Celery worker."""
    settings = get_settings()
    run_uuid = uuid.UUID(job_run_id)
    worker_name = getattr(getattr(self, "request", None), "hostname", None) or settings.worker_name
    celery_task_id = getattr(getattr(self, "request", None), "id", None)

    try:
        return execute_job_run(
            job_run_id=run_uuid,
            worker_name=worker_name,
            worker_id=get_runtime_worker_id(),
            session_factory=SessionLocal,
            celery_task_id=celery_task_id,
        )
    except SoftTimeLimitExceeded:
        now = datetime.now(UTC)
        with SessionLocal() as db:
            run = db.get(JobRun, run_uuid)
            if run is not None and run.status == RunStatus.RUNNING:
                run.status = RunStatus.TIMED_OUT
                run.completed_at = now
                run.error_message = "Celery soft time limit exceeded."
                db.add(
                    ExecutionLog(
                        job_run_id=run_uuid,
                        level=LogLevel.ERROR,
                        message="Task exceeded Celery soft time limit.",
                        metadata_json={"worker": worker_name},
                    )
                )
                db.commit()
        return {"job_run_id": job_run_id, "status": RunStatus.TIMED_OUT.value}
