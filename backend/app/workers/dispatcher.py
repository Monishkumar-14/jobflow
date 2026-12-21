"""Reliable DB-to-broker publisher implementing the Transactional Outbox pattern."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models.enums import OutboxStatus, RunStatus
from app.models.job import Job
from app.models.job_run import JobRun
from app.models.outbox_event import OutboxEvent
from app.workers.queues import queue_for_priority

logger = logging.getLogger(__name__)

TaskPublisher = Callable[[str, str, int, int], str]


@dataclass(slots=True)
class OutboxDispatchResult:
    """Summary of a single outbox flush cycle."""

    attempted: int = 0
    published: int = 0
    failed: int = 0
    skipped_cancelled: int = 0


def default_celery_publisher(
    job_run_id: str,
    queue_name: str,
    priority: int,
    timeout_seconds: int,
) -> str:
    """Publish a JobRun execution task to Redis via Celery and return the task ID."""
    from app.workers.tasks import execute_job_run_task

    async_result = execute_job_run_task.apply_async(
        args=[job_run_id],
        queue=queue_name,
        routing_key=queue_name,
        priority=priority,
        soft_time_limit=timeout_seconds,
        time_limit=timeout_seconds + 15,
    )
    return str(async_result.id)


def enqueue_outbox_event(db: Session, *, job_run: JobRun) -> OutboxEvent:
    """Insert a PENDING outbox event inside the caller's active transaction."""
    queue_name = queue_for_priority(job_run.priority)
    event = OutboxEvent(
        job_run_id=job_run.id,
        event_type="job_run.dispatch",
        queue_name=queue_name,
        priority=job_run.priority,
        payload={
            "job_run_id": str(job_run.id),
            "job_id": str(job_run.job_id),
            "queue_name": queue_name,
            "priority": job_run.priority,
        },
        status=OutboxStatus.PENDING,
        attempts=0,
    )
    db.add(event)
    return event


class OutboxDispatcher:
    """Publishes pending outbox events to Celery/Redis with safe retry on broker failure."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session] = SessionLocal,
        publisher: TaskPublisher = default_celery_publisher,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._publisher = publisher
        self._settings = settings or get_settings()

    def dispatch_pending(self, *, batch_size: int | None = None) -> OutboxDispatchResult:
        limit = batch_size or self._settings.outbox_batch_size
        result = OutboxDispatchResult()
        now = datetime.now(UTC)

        with self._session_factory() as db:
            is_postgresql = db.bind is not None and db.bind.dialect.name == "postgresql"
            stmt = (
                select(OutboxEvent)
                .where(OutboxEvent.status == OutboxStatus.PENDING)
                .order_by(OutboxEvent.priority.desc(), OutboxEvent.created_at.asc())
                .limit(limit)
            )
            if is_postgresql:
                stmt = stmt.with_for_update(skip_locked=True)

            events = list(db.scalars(stmt).all())
            for event in events:
                result.attempted += 1
                self._publish_single(db, event, now, result)

            db.commit()

        return result

    def _publish_single(
        self,
        db: Session,
        event: OutboxEvent,
        now: datetime,
        result: OutboxDispatchResult,
    ) -> None:
        run = db.get(JobRun, event.job_run_id)
        if run is None or run.status == RunStatus.CANCELLED:
            event.status = OutboxStatus.PUBLISHED
            event.published_at = now
            event.last_error = "Skipped dispatch because run was deleted or cancelled."
            result.skipped_cancelled += 1
            return

        if run.status != RunStatus.PENDING:
            event.status = OutboxStatus.PUBLISHED
            event.published_at = now
            return

        job = db.get(Job, run.job_id)
        timeout_seconds = job.timeout_seconds if job is not None else 300

        try:
            celery_task_id = self._publisher(
                str(run.id),
                event.queue_name,
                event.priority,
                timeout_seconds,
            )
        except Exception as exc:
            event.attempts += 1
            event.last_error = str(exc)
            result.failed += 1
            logger.warning(
                "Outbox broker publish failed; will retry on next tick",
                extra={
                    "outbox_event_id": str(event.id),
                    "job_run_id": str(run.id),
                    "attempts": event.attempts,
                    "error": str(exc),
                },
            )
            return

        # Atomic transition PENDING -> QUEUED only if not cancelled concurrently.
        upd = (
            update(JobRun)
            .where(JobRun.id == run.id, JobRun.status == RunStatus.PENDING)
            .values(
                status=RunStatus.QUEUED,
                celery_task_id=celery_task_id,
                queued_at=now,
                updated_at=now,
            )
        )
        db.execute(upd)
        event.status = OutboxStatus.PUBLISHED
        event.attempts += 1
        event.published_at = now
        event.last_error = None
        result.published += 1
        logger.debug(
            "Published outbox event to broker",
            extra={
                "job_run_id": str(run.id),
                "queue": event.queue_name,
                "celery_task_id": celery_task_id,
            },
        )


def dispatch_single_run_best_effort(
    *,
    job_run_id: uuid.UUID,
    session_factory: sessionmaker[Session] = SessionLocal,
    publisher: TaskPublisher = default_celery_publisher,
) -> None:
    """Attempt immediate outbox publish; failures remain pending for scheduler recovery."""
    dispatcher = OutboxDispatcher(session_factory=session_factory, publisher=publisher)
    try:
        dispatcher.dispatch_pending()
    except Exception as exc:
        logger.warning(
            "Immediate outbox flush skipped; scheduler will retry",
            extra={"job_run_id": str(job_run_id), "error": str(exc)},
        )
