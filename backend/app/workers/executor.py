"""Reusable job execution engine with exclusive DB leases, retries, DLQ, and DAG hooks."""

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import job_run_id_ctx
from app.models.enums import FailureKind, LogLevel, RunStatus, WorkerStatus
from app.models.execution_log import ExecutionLog
from app.models.job import Job
from app.models.job_run import JobRun
from app.models.worker import Worker
from app.recovery.service import (
    compute_retry_delay_for_job,
    record_recovery_event,
    upsert_dead_letter_job,
)
from app.workers.handlers import (
    ExecutionContext,
    PermanentJobError,
    RetryableJobError,
    TaskCancelledError,
    TaskExecutionTimeoutError,
)
from app.workers.registry import TaskHandlerRegistry, task_registry

logger = logging.getLogger(__name__)


def _append_log(
    session_factory: sessionmaker[Session],
    *,
    job_run_id: uuid.UUID,
    level: LogLevel,
    message: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    with session_factory() as log_db:
        log_db.add(
            ExecutionLog(
                job_run_id=job_run_id,
                level=level,
                message=message,
                metadata_json=metadata or {},
            )
        )
        log_db.commit()


def _adjust_worker_load(
    session_factory: sessionmaker[Session],
    *,
    worker_id: uuid.UUID | None,
    delta: int,
) -> None:
    if worker_id is None:
        return
    now = datetime.now(UTC)
    with session_factory() as db:
        worker = db.get(Worker, worker_id)
        if worker is None:
            return
        worker.active_tasks = max(0, worker.active_tasks + delta)
        worker.last_heartbeat_at = now
        if worker.status not in {WorkerStatus.OFFLINE, WorkerStatus.DRAINING}:
            worker.status = WorkerStatus.BUSY if worker.active_tasks > 0 else WorkerStatus.IDLE
        db.add(worker)
        db.commit()


def execute_job_run(
    *,
    job_run_id: uuid.UUID,
    worker_name: str,
    worker_id: uuid.UUID | None = None,
    session_factory: sessionmaker[Session],
    registry: TaskHandlerRegistry = task_registry,
    celery_task_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Claim with exclusive lease, execute, classify failure, retry/DLQ, and notify DAG."""
    cfg = settings or get_settings()
    started_at = datetime.now(UTC)
    lease_expires_at = started_at + timedelta(seconds=cfg.job_lease_duration_seconds)
    perf_start = time.perf_counter()
    corr_token = job_run_id_ctx.set(str(job_run_id))

    try:
        return _execute_job_run_inner(
            job_run_id=job_run_id,
            worker_name=worker_name,
            worker_id=worker_id,
            session_factory=session_factory,
            registry=registry,
            celery_task_id=celery_task_id,
            cfg=cfg,
            started_at=started_at,
            lease_expires_at=lease_expires_at,
            perf_start=perf_start,
        )
    finally:
        job_run_id_ctx.reset(corr_token)


def _execute_job_run_inner(
    *,
    job_run_id: uuid.UUID,
    worker_name: str,
    worker_id: uuid.UUID | None,
    session_factory: sessionmaker[Session],
    registry: TaskHandlerRegistry,
    celery_task_id: str | None,
    cfg: Settings,
    started_at: datetime,
    lease_expires_at: datetime,
    perf_start: float,
) -> dict[str, Any]:

    # Atomically claim exclusive ownership if still PENDING or QUEUED.
    with session_factory() as db:
        claim_stmt = (
            update(JobRun)
            .where(
                JobRun.id == job_run_id,
                JobRun.status.in_([RunStatus.PENDING, RunStatus.QUEUED]),
            )
            .values(
                status=RunStatus.RUNNING,
                worker_id=worker_id,
                lease_owner_worker_id=worker_id,
                lease_expires_at=lease_expires_at,
                celery_task_id=celery_task_id,
                started_at=started_at,
                updated_at=started_at,
            )
        )
        claim_res = db.execute(claim_stmt)
        if (claim_res.rowcount or 0) == 0:
            db.rollback()
            existing = db.get(JobRun, job_run_id)
            state = existing.status.value if existing else "missing"
            if existing is not None:
                record_recovery_event(
                    db,
                    event_type="duplicate_delivery_ignored",
                    job_run_id=job_run_id,
                    worker_id=worker_id,
                    attempt=existing.attempt,
                    reason=f"Duplicate delivery ignored while run is in state '{state}'.",
                    metadata={"worker_name": worker_name},
                )
                db.commit()
            return {"job_run_id": str(job_run_id), "status": state, "skipped": True}

        run = db.get(JobRun, job_run_id)
        assert run is not None
        job = db.get(Job, run.job_id)
        if job is None:
            now = datetime.now(UTC)
            run.status = RunStatus.FAILED
            run.completed_at = now
            run.lease_owner_worker_id = None
            run.lease_expires_at = None
            run.failure_kind = FailureKind.PERMANENT.value
            run.duration_ms = round((time.perf_counter() - perf_start) * 1000, 2)
            run.error_message = "Parent job definition no longer exists."
            db.commit()
            return {"job_run_id": str(job_run_id), "status": RunStatus.FAILED.value}

        job_name = job.name
        job_type = job.job_type
        raw_payload = dict(job.payload or {})
        timeout_seconds = job.timeout_seconds
        max_retries = job.max_retries
        retry_delay_seconds = job.retry_delay_seconds
        current_attempt = run.attempt
        db.commit()

    _adjust_worker_load(session_factory, worker_id=worker_id, delta=1)

    def _log(level: LogLevel, message: str, metadata: dict[str, Any] | None = None) -> None:
        _append_log(
            session_factory,
            job_run_id=job_run_id,
            level=level,
            message=message,
            metadata=metadata,
        )

    def _is_cancelled() -> bool:
        with session_factory() as check_db:
            status_val = check_db.get(JobRun, job_run_id)
            return status_val is not None and status_val.status == RunStatus.CANCELLED

    _log(
        LogLevel.INFO,
        f"Job run started on worker '{worker_name}' (attempt {current_attempt})",
        {
            "job_type": job_type.value,
            "attempt": current_attempt,
            "timeout_seconds": timeout_seconds,
        },
    )

    final_status = RunStatus.COMPLETED
    result_payload: dict[str, Any] | None = None
    error_message: str | None = None
    failure_kind: FailureKind | None = None
    retryable_failure = False

    try:
        registered = registry.get(job_type)
        validated_params = registered.params_model.model_validate(raw_payload)
        ctx = ExecutionContext(
            job_run_id=str(job_run_id),
            job_name=job_name,
            worker_name=worker_name,
            deadline_monotonic=perf_start + timeout_seconds,
            log=_log,
            is_cancelled=_is_cancelled,
        )
        result_payload = registered.handler(validated_params, ctx)
        if _is_cancelled():
            final_status = RunStatus.CANCELLED
            error_message = "Job run was cancelled before completion."
            result_payload = None
    except TaskCancelledError as exc:
        final_status = RunStatus.CANCELLED
        error_message = str(exc)
        _log(LogLevel.WARNING, error_message, {"worker": worker_name})
    except TaskExecutionTimeoutError as exc:
        final_status = RunStatus.TIMED_OUT
        error_message = str(exc)
        failure_kind = FailureKind.TIMEOUT
        retryable_failure = True
        _log(LogLevel.ERROR, error_message, {"timeout_seconds": timeout_seconds})
    except PermanentJobError as exc:
        final_status = RunStatus.FAILED
        error_message = str(exc)
        failure_kind = FailureKind.PERMANENT
        _log(LogLevel.ERROR, f"Permanent job failure: {exc}", {"failure_kind": "permanent"})
    except ValidationError as exc:
        final_status = RunStatus.FAILED
        failure_kind = FailureKind.PERMANENT
        sanitized_errors = [
            {
                "loc": ".".join(str(part) for part in err.get("loc", ())),
                "msg": err.get("msg", "Invalid parameter"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        error_message = f"Invalid job parameters: {sanitized_errors}"
        _log(LogLevel.ERROR, "Job parameter validation failed", {"errors": sanitized_errors})
    except RetryableJobError as exc:
        final_status = RunStatus.FAILED
        error_message = str(exc)
        failure_kind = FailureKind.RETRYABLE
        retryable_failure = True
        _log(LogLevel.WARNING, f"Retryable job failure: {exc}", {"failure_kind": "retryable"})
    except Exception as exc:
        final_status = RunStatus.FAILED
        error_message = str(exc)
        failure_kind = FailureKind.RETRYABLE
        retryable_failure = True
        _log(LogLevel.ERROR, f"Job execution failed: {exc}", {"exception_type": type(exc).__name__})
        logger.exception("Task execution failed", extra={"job_run_id": str(job_run_id)})
    finally:
        _adjust_worker_load(session_factory, worker_id=worker_id, delta=-1)

    finished_at = datetime.now(UTC)
    duration_ms = round((time.perf_counter() - perf_start) * 1000, 2)
    next_retry_at: datetime | None = None
    dead_lettered = False

    with session_factory() as db:
        run = db.get(JobRun, job_run_id)
        job = db.get(Job, run.job_id) if run is not None else None
        if run is not None:
            # Never overwrite an external CANCELLED transition.
            if run.status == RunStatus.CANCELLED:
                final_status = RunStatus.CANCELLED
                retryable_failure = False

            # Decide between automatic retry (exponential backoff) vs terminal DLQ failure.
            if retryable_failure and current_attempt <= max_retries:
                delay_seconds = compute_retry_delay_for_job(
                    attempt=current_attempt,
                    job_retry_delay_seconds=retry_delay_seconds,
                    settings=cfg,
                )
                next_retry_at = finished_at + timedelta(seconds=delay_seconds)
                final_status = RunStatus.RETRYING
                run.next_retry_at = next_retry_at
                record_recovery_event(
                    db,
                    event_type="retry_scheduled",
                    job_run_id=run.id,
                    worker_id=worker_id,
                    attempt=current_attempt,
                    reason=error_message,
                    metadata={
                        "delay_seconds": delay_seconds,
                        "next_retry_at": next_retry_at.isoformat(),
                    },
                )
            elif final_status in {RunStatus.FAILED, RunStatus.TIMED_OUT}:
                dlq_kind = (
                    "permanent"
                    if failure_kind == FailureKind.PERMANENT
                    else (
                        "timeout_exhausted"
                        if failure_kind == FailureKind.TIMEOUT
                        else "retryable_exhausted"
                    )
                )
                upsert_dead_letter_job(
                    db,
                    job_run=run,
                    job=job,
                    failure_kind=dlq_kind,
                    error_message=error_message,
                )
                dead_lettered = True
                record_recovery_event(
                    db,
                    event_type="dead_lettered",
                    job_run_id=run.id,
                    worker_id=worker_id,
                    attempt=current_attempt,
                    reason=error_message,
                    metadata={"failure_kind": dlq_kind},
                )

            run.status = final_status
            run.lease_owner_worker_id = None
            run.lease_expires_at = None
            run.duration_ms = duration_ms
            run.result = result_payload
            run.error_message = error_message
            run.failure_kind = failure_kind.value if failure_kind else None
            if error_message is not None:
                run.last_error_at = finished_at
            if final_status == RunStatus.RETRYING:
                run.completed_at = None
            else:
                run.completed_at = finished_at
            if final_status == RunStatus.CANCELLED and run.cancelled_at is None:
                run.cancelled_at = finished_at
            db.commit()

    _log(
        LogLevel.INFO if final_status == RunStatus.COMPLETED else LogLevel.WARNING,
        f"Job run finished with status '{final_status.value}'",
        {
            "duration_ms": duration_ms,
            "worker": worker_name,
            "dead_lettered": dead_lettered,
            "next_retry_at": next_retry_at.isoformat() if next_retry_at else None,
        },
    )

    # Do NOT fail downstream DAG nodes while a JobRun is waiting to auto-retry!
    if final_status != RunStatus.RETRYING:
        try:
            from app.workflows.orchestrator import sync_node_run_from_job_run

            sync_node_run_from_job_run(session_factory, job_run_id=job_run_id)
        except Exception as exc:
            logger.exception(
                "Failed to advance parent workflow run",
                exc_info=exc,
                extra={"job_run_id": str(job_run_id)},
            )

    return {
        "job_run_id": str(job_run_id),
        "status": final_status.value,
        "duration_ms": duration_ms,
        "worker": worker_name,
        "result": result_payload,
        "error_message": error_message,
        "next_retry_at": next_retry_at.isoformat() if next_retry_at else None,
        "dead_lettered": dead_lettered,
    }
