"""Crash detection, execution lease recovery, due-retry dispatch, and DLQ helpers."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models.enums import (
    DeadLetterStatus,
    FailureKind,
    OutboxStatus,
    RunStatus,
    WorkerStatus,
)
from app.models.job import Job
from app.models.job_run import JobRun
from app.models.outbox_event import OutboxEvent
from app.models.recovery import DeadLetterJob, RecoveryEvent
from app.models.worker import Worker
from app.recovery.backoff import compute_backoff_seconds
from app.workers.dispatcher import enqueue_outbox_event
from app.workers.queues import queue_for_priority

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RecoveryCycleResult:
    """Summary counters produced by a single RecoveryService cycle."""

    dead_workers_marked: int = 0
    orphaned_runs_recovered: int = 0
    orphaned_runs_dead_lettered: int = 0
    retries_dispatched: int = 0


def record_recovery_event(
    db: Session,
    *,
    event_type: str,
    job_run_id: uuid.UUID | None = None,
    worker_id: uuid.UUID | None = None,
    attempt: int | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> RecoveryEvent:
    event = RecoveryEvent(
        event_type=event_type,
        job_run_id=job_run_id,
        worker_id=worker_id,
        attempt=attempt,
        reason=reason,
        metadata_json=metadata or {},
    )
    db.add(event)
    return event


def upsert_dead_letter_job(
    db: Session,
    *,
    job_run: JobRun,
    job: Job | None,
    failure_kind: str,
    error_message: str | None,
) -> DeadLetterJob:
    """Persist or update a dead-letter entry for a terminally failed JobRun."""
    existing = db.scalar(select(DeadLetterJob).where(DeadLetterJob.job_run_id == job_run.id))
    if existing is not None:
        existing.failure_kind = failure_kind
        existing.attempts = job_run.attempt
        existing.error_message = error_message
        existing.last_worker_id = job_run.worker_id
        existing.status = DeadLetterStatus.UNRESOLVED
        existing.resolved_at = None
        db.add(existing)
        return existing

    dlq = DeadLetterJob(
        job_run_id=job_run.id,
        job_id=job_run.job_id,
        failure_kind=failure_kind,
        attempts=job_run.attempt,
        error_message=error_message,
        last_worker_id=job_run.worker_id,
        payload_snapshot=dict(job.payload or {}) if job is not None else {},
        status=DeadLetterStatus.UNRESOLVED,
    )
    db.add(dlq)
    return dlq


def reset_or_enqueue_outbox(db: Session, *, job_run: JobRun) -> None:
    """Reset an existing OutboxEvent to PENDING or create one so broker dispatch retries."""
    existing = db.scalar(select(OutboxEvent).where(OutboxEvent.job_run_id == job_run.id))
    queue_name = queue_for_priority(job_run.priority)
    if existing is not None:
        existing.status = OutboxStatus.PENDING
        existing.queue_name = queue_name
        existing.priority = job_run.priority
        existing.published_at = None
        existing.last_error = None
        db.add(existing)
    else:
        enqueue_outbox_event(db, job_run=job_run)


class RecoveryService:
    """Detects dead workers, recovers expired execution leases, and dispatches due retries."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session] = SessionLocal,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings or get_settings()

    def run_cycle(self, *, now: datetime | None = None) -> RecoveryCycleResult:
        ts = now.astimezone(UTC) if now and now.tzinfo else (now or datetime.now(UTC))
        result = RecoveryCycleResult()

        with self._session_factory() as db:
            dead_worker_ids = self._detect_dead_workers(db, ts, result)
            self._recover_orphaned_runs(db, ts, dead_worker_ids, result)
            self._process_due_retries(db, ts, result)
            db.commit()

        return result

    def _detect_dead_workers(
        self,
        db: Session,
        now: datetime,
        result: RecoveryCycleResult,
    ) -> list[uuid.UUID]:
        cutoff = now - timedelta(seconds=self._settings.worker_heartbeat_timeout_seconds)
        stale_workers = list(
            db.scalars(
                select(Worker).where(
                    Worker.status != WorkerStatus.OFFLINE,
                    Worker.last_heartbeat_at.is_not(None),
                    Worker.last_heartbeat_at < cutoff,
                )
            ).all()
        )
        dead_ids: list[uuid.UUID] = []
        for worker in stale_workers:
            worker.status = WorkerStatus.OFFLINE
            worker.active_tasks = 0
            db.add(worker)
            dead_ids.append(worker.id)
            result.dead_workers_marked += 1
            record_recovery_event(
                db,
                event_type="worker_marked_offline",
                worker_id=worker.id,
                reason=(
                    f"Heartbeat missed beyond {self._settings.worker_heartbeat_timeout_seconds}s"
                ),
                metadata={"worker_name": worker.name},
            )
            logger.warning(
                "Worker marked offline after missed heartbeat",
                extra={"worker_id": str(worker.id), "worker_name": worker.name},
            )
        return dead_ids

    def _recover_orphaned_runs(
        self,
        db: Session,
        now: datetime,
        dead_worker_ids: list[uuid.UUID],
        result: RecoveryCycleResult,
    ) -> None:
        running_runs = list(
            db.scalars(select(JobRun).where(JobRun.status == RunStatus.RUNNING)).all()
        )
        offline_worker_ids = set(dead_worker_ids)
        # Also include any worker already marked OFFLINE holding a RUNNING lease.
        existing_offline = db.scalars(
            select(Worker.id).where(Worker.status == WorkerStatus.OFFLINE)
        ).all()
        offline_worker_ids.update(existing_offline)

        dead_lettered_run_ids: list[uuid.UUID] = []
        for run in running_runs:
            lease_expired = False
            if run.lease_expires_at is not None:
                exp = (
                    run.lease_expires_at.astimezone(UTC)
                    if run.lease_expires_at.tzinfo
                    else run.lease_expires_at.replace(tzinfo=UTC)
                )
                lease_expired = exp <= now

            owner_dead = (
                run.lease_owner_worker_id is not None
                and run.lease_owner_worker_id in offline_worker_ids
            ) or (run.worker_id is not None and run.worker_id in offline_worker_ids)

            if not lease_expired and not owner_dead:
                continue

            reason = "Worker heartbeat offline" if owner_dead else "Execution lease expired"
            job = db.get(Job, run.job_id)
            max_retries = job.max_retries if job is not None else 0

            # Atomic CAS ensures two recovery workers never double-recover the same run.
            if run.attempt <= max_retries:
                next_attempt = run.attempt + 1
                cas = (
                    update(JobRun)
                    .where(JobRun.id == run.id, JobRun.status == RunStatus.RUNNING)
                    .values(
                        status=RunStatus.PENDING,
                        attempt=next_attempt,
                        worker_id=None,
                        lease_owner_worker_id=None,
                        lease_expires_at=None,
                        celery_task_id=None,
                        next_retry_at=None,
                        failure_kind=FailureKind.WORKER_CRASH.value,
                        error_message=f"Recovered after {reason.lower()}.",
                        last_error_at=now,
                        updated_at=now,
                    )
                )
                res = db.execute(cas)
                if (res.rowcount or 0) == 0:
                    continue
                db.refresh(run)
                reset_or_enqueue_outbox(db, job_run=run)
                result.orphaned_runs_recovered += 1
                record_recovery_event(
                    db,
                    event_type="run_recovered",
                    job_run_id=run.id,
                    attempt=next_attempt,
                    reason=reason,
                )
            else:
                cas = (
                    update(JobRun)
                    .where(JobRun.id == run.id, JobRun.status == RunStatus.RUNNING)
                    .values(
                        status=RunStatus.FAILED,
                        lease_owner_worker_id=None,
                        lease_expires_at=None,
                        completed_at=now,
                        failure_kind=FailureKind.WORKER_CRASH.value,
                        error_message=f"{reason}; maximum retries ({max_retries}) exhausted.",
                        last_error_at=now,
                        updated_at=now,
                    )
                )
                res = db.execute(cas)
                if (res.rowcount or 0) == 0:
                    continue
                db.refresh(run)
                upsert_dead_letter_job(
                    db,
                    job_run=run,
                    job=job,
                    failure_kind="worker_crash_exhausted",
                    error_message=run.error_message,
                )
                result.orphaned_runs_dead_lettered += 1
                dead_lettered_run_ids.append(run.id)
                record_recovery_event(
                    db,
                    event_type="dead_lettered",
                    job_run_id=run.id,
                    attempt=run.attempt,
                    reason=f"{reason} (retries exhausted)",
                )

        if dead_lettered_run_ids:
            db.flush()
            from app.workflows.orchestrator import sync_node_run_from_job_run

            db.commit()
            for run_id in dead_lettered_run_ids:
                sync_node_run_from_job_run(self._session_factory, job_run_id=run_id)

    def _process_due_retries(
        self,
        db: Session,
        now: datetime,
        result: RecoveryCycleResult,
    ) -> None:
        due_runs = list(
            db.scalars(
                select(JobRun).where(
                    JobRun.status == RunStatus.RETRYING,
                    JobRun.next_retry_at.is_not(None),
                    JobRun.next_retry_at <= now,
                )
            ).all()
        )
        for run in due_runs:
            next_attempt = run.attempt + 1
            cas = (
                update(JobRun)
                .where(JobRun.id == run.id, JobRun.status == RunStatus.RETRYING)
                .values(
                    status=RunStatus.PENDING,
                    attempt=next_attempt,
                    worker_id=None,
                    lease_owner_worker_id=None,
                    lease_expires_at=None,
                    celery_task_id=None,
                    next_retry_at=None,
                    updated_at=now,
                )
            )
            res = db.execute(cas)
            if (res.rowcount or 0) == 0:
                continue
            db.refresh(run)
            reset_or_enqueue_outbox(db, job_run=run)
            result.retries_dispatched += 1
            record_recovery_event(
                db,
                event_type="retry_dispatched",
                job_run_id=run.id,
                attempt=next_attempt,
                reason="Backoff interval elapsed; requeued for execution.",
            )


def schedule_manual_retry(
    db: Session,
    *,
    job_run: JobRun,
    actor_user_id: uuid.UUID,
) -> JobRun:
    """Manually requeue a terminally failed, timed-out, or cancelled JobRun."""
    now = datetime.now(UTC)
    job_run.status = RunStatus.PENDING
    job_run.attempt += 1
    job_run.worker_id = None
    job_run.lease_owner_worker_id = None
    job_run.lease_expires_at = None
    job_run.celery_task_id = None
    job_run.next_retry_at = None
    job_run.started_at = None
    job_run.completed_at = None
    job_run.cancelled_at = None
    job_run.duration_ms = None
    job_run.error_message = None
    job_run.failure_kind = None
    db.add(job_run)

    dlq = db.scalar(select(DeadLetterJob).where(DeadLetterJob.job_run_id == job_run.id))
    if dlq is not None:
        dlq.status = DeadLetterStatus.REQUEUED
        dlq.resolved_at = now
        dlq.resolved_by_id = actor_user_id
        db.add(dlq)

    reset_or_enqueue_outbox(db, job_run=job_run)
    record_recovery_event(
        db,
        event_type="manual_retry",
        job_run_id=job_run.id,
        attempt=job_run.attempt,
        reason="Manual retry requested by user.",
        metadata={"actor_user_id": str(actor_user_id)},
    )
    db.commit()
    db.refresh(job_run)
    return job_run


def compute_retry_delay_for_job(
    *,
    attempt: int,
    job_retry_delay_seconds: int,
    settings: Settings | None = None,
) -> float:
    cfg = settings or get_settings()
    base = (
        float(job_retry_delay_seconds)
        if job_retry_delay_seconds > 0
        else (cfg.retry_base_delay_seconds)
    )
    return compute_backoff_seconds(
        attempt,
        base_delay_seconds=base,
        multiplier=cfg.retry_backoff_multiplier,
        max_delay_seconds=cfg.retry_max_delay_seconds,
        jitter_ratio=cfg.retry_jitter_ratio,
    )
