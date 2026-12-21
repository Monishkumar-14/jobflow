"""Custom database-coordinated scheduling engine.

Uses PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` when running on PostgreSQL,
and atomic conditional updates + unique occurrence constraints on SQLite so
concurrent scheduler instances never create duplicate JobRun records.
"""

import logging
import signal
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.models.enums import (
    JobStatus,
    MisfirePolicy,
    RunStatus,
    ScheduleStatus,
    ScheduleType,
)
from app.models.job import Job
from app.models.job_run import JobRun
from app.models.schedule import Schedule
from app.scheduler.cron import (
    InvalidCronError,
    InvalidTimezoneError,
    build_occurrence_id,
    compute_next_cron_run,
    ensure_utc,
    resolve_due_cron_occurrences,
)
from app.workers.dispatcher import OutboxDispatcher, enqueue_outbox_event

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class SchedulerTickResult:
    """Metrics describing what happened during a single scheduler poll cycle."""

    claimed_schedules: int = 0
    created_runs: int = 0
    skipped_duplicates: int = 0
    skipped_misfires: int = 0
    skipped_inactive_jobs: int = 0
    errored_schedules: int = 0


class SchedulerEngine:
    """Periodically polls due schedules and creates PENDING JobRun records."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session] = SessionLocal,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings or get_settings()
        self._stop_event = threading.Event()

    @property
    def instance_id(self) -> str:
        return self._settings.scheduler_instance_id

    @property
    def is_stopping(self) -> bool:
        return self._stop_event.is_set()

    def stop(self) -> None:
        """Signal the scheduler loop to exit cleanly after the current tick."""
        logger.info(
            "Scheduler shutdown requested",
            extra={"scheduler_instance": self.instance_id},
        )
        self._stop_event.set()

    def register_signal_handlers(self) -> None:
        """Attach SIGINT and SIGTERM handlers for graceful container/process shutdown."""

        def _handle_signal(signum: int, _frame: Any) -> None:
            logger.info(
                "Received termination signal",
                extra={"signal": signum, "scheduler_instance": self.instance_id},
            )
            self.stop()

        signal.signal(signal.SIGINT, _handle_signal)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _handle_signal)

    def run_forever(self) -> None:
        """Run the scheduling loop until stop() is called."""
        self.register_signal_handlers()
        interval = self._settings.scheduler_poll_interval_seconds
        logger.info(
            "JobFlow custom scheduler started",
            extra={
                "scheduler_instance": self.instance_id,
                "poll_interval_seconds": interval,
                "batch_size": self._settings.scheduler_batch_size,
            },
        )

        while not self._stop_event.is_set():
            try:
                result = self.run_once()
                if result.claimed_schedules > 0 or result.errored_schedules > 0:
                    logger.info(
                        "Scheduler tick processed due schedules",
                        extra={
                            "scheduler_instance": self.instance_id,
                            "claimed_schedules": result.claimed_schedules,
                            "created_runs": result.created_runs,
                            "skipped_duplicates": result.skipped_duplicates,
                            "skipped_misfires": result.skipped_misfires,
                            "skipped_inactive_jobs": result.skipped_inactive_jobs,
                            "errored_schedules": result.errored_schedules,
                        },
                    )
                if self._settings.recovery_enabled:
                    from app.recovery.service import RecoveryService

                    recovery_result = RecoveryService(
                        session_factory=self._session_factory,
                        settings=self._settings,
                    ).run_cycle()
                    if (
                        recovery_result.dead_workers_marked > 0
                        or recovery_result.orphaned_runs_recovered > 0
                        or recovery_result.retries_dispatched > 0
                    ):
                        logger.info(
                            "Scheduler recovery cycle completed",
                            extra={
                                "dead_workers_marked": recovery_result.dead_workers_marked,
                                "orphaned_runs_recovered": recovery_result.orphaned_runs_recovered,
                                "orphaned_runs_dead_lettered": (
                                    recovery_result.orphaned_runs_dead_lettered
                                ),
                                "retries_dispatched": recovery_result.retries_dispatched,
                            },
                        )
                if self._settings.outbox_dispatch_enabled:
                    dispatcher = OutboxDispatcher(
                        session_factory=self._session_factory,
                        settings=self._settings,
                    )
                    dispatch_result = dispatcher.dispatch_pending()
                    if dispatch_result.published > 0 or dispatch_result.failed > 0:
                        logger.info(
                            "Scheduler flushed outbox events to Celery/Redis",
                            extra={
                                "scheduler_instance": self.instance_id,
                                "published": dispatch_result.published,
                                "failed": dispatch_result.failed,
                                "skipped_cancelled": dispatch_result.skipped_cancelled,
                            },
                        )
            except Exception as exc:
                logger.exception(
                    "Unexpected error during scheduler tick",
                    exc_info=exc,
                    extra={"scheduler_instance": self.instance_id},
                )

            self._stop_event.wait(timeout=interval)

        logger.info(
            "JobFlow custom scheduler stopped gracefully",
            extra={"scheduler_instance": self.instance_id},
        )

    def run_once(self, *, now: datetime | None = None) -> SchedulerTickResult:
        """Execute one atomic polling cycle and return tick metrics."""
        tick_now = ensure_utc(now) if now is not None else datetime.now(UTC)
        summary = SchedulerTickResult()

        with self._session_factory() as db:
            is_postgresql = db.bind is not None and db.bind.dialect.name == "postgresql"
            if is_postgresql:
                self._run_postgresql_tick(db, tick_now, summary)
            else:
                self._run_portable_tick(db, tick_now, summary)

            # Also trigger any due cron-scheduled DAG workflows (Phase 5).
            from app.workflows.orchestrator import poll_due_workflows

            wf_triggered = poll_due_workflows(
                db,
                tick_now=tick_now,
                batch_size=self._settings.scheduler_batch_size,
            )
            if wf_triggered:
                summary.claimed_schedules += wf_triggered
                db.commit()

        return summary

    def _run_postgresql_tick(
        self,
        db: Session,
        tick_now: datetime,
        summary: SchedulerTickResult,
    ) -> None:
        """Claim and advance due schedules using PostgreSQL FOR UPDATE SKIP LOCKED."""
        stmt = (
            select(Schedule)
            .where(
                Schedule.status == ScheduleStatus.ACTIVE,
                Schedule.is_active.is_(True),
                Schedule.next_run_at.is_not(None),
                Schedule.next_run_at <= tick_now,
            )
            .order_by(
                Schedule.priority.desc(),
                Schedule.next_run_at.asc(),
                Schedule.created_at.asc(),
            )
            .limit(self._settings.scheduler_batch_size)
            .with_for_update(skip_locked=True)
        )
        due_schedules = list(db.scalars(stmt).all())

        for schedule in due_schedules:
            summary.claimed_schedules += 1
            self._process_schedule(db, schedule, tick_now, summary)

        db.commit()

    def _run_portable_tick(
        self,
        db: Session,
        tick_now: datetime,
        summary: SchedulerTickResult,
    ) -> None:
        """Claim due schedules safely on SQLite via atomic conditional UPDATE + unique keys."""
        candidate_stmt = (
            select(Schedule.id, Schedule.next_run_at)
            .where(
                Schedule.status == ScheduleStatus.ACTIVE,
                Schedule.is_active.is_(True),
                Schedule.next_run_at.is_not(None),
                Schedule.next_run_at <= tick_now,
            )
            .order_by(
                Schedule.priority.desc(),
                Schedule.next_run_at.asc(),
                Schedule.created_at.asc(),
            )
            .limit(self._settings.scheduler_batch_size)
        )
        candidates = list(db.execute(candidate_stmt).all())

        for schedule_id, expected_next_run_at in candidates:
            schedule = db.get(Schedule, schedule_id)
            if schedule is None or schedule.next_run_at is None:
                continue

            # Compute transition values before attempting the atomic compare-and-swap claim.
            plan = self._plan_schedule_transition(db, schedule, tick_now)
            if plan is None:
                continue

            (
                occurrences_to_fire,
                new_status,
                new_is_active,
                new_next_run_at,
                new_last_run_at,
                new_last_error,
                misfire_skipped,
                inactive_job_skipped,
                errored,
            ) = plan

            # Atomic CAS update: only ONE concurrent scheduler wins the transition!
            cas_stmt = (
                update(Schedule)
                .where(
                    Schedule.id == schedule_id,
                    Schedule.status == ScheduleStatus.ACTIVE,
                    Schedule.is_active.is_(True),
                    Schedule.next_run_at == expected_next_run_at,
                )
                .values(
                    status=new_status,
                    is_active=new_is_active,
                    next_run_at=new_next_run_at,
                    last_run_at=new_last_run_at,
                    last_error=new_last_error,
                    updated_at=tick_now,
                )
            )
            claim_result = db.execute(cas_stmt)
            if (claim_result.rowcount or 0) == 0:
                # Another concurrent scheduler instance already claimed this occurrence.
                db.rollback()
                continue

            summary.claimed_schedules += 1
            if errored:
                summary.errored_schedules += 1
            if misfire_skipped:
                summary.skipped_misfires += 1
            if inactive_job_skipped:
                summary.skipped_inactive_jobs += 1

            for occurrence_utc in occurrences_to_fire:
                created = self._insert_pending_run(
                    db=db,
                    schedule_id=schedule.id,
                    job_id=schedule.job_id,
                    priority=schedule.priority,
                    scheduled_for_utc=occurrence_utc,
                )
                if created:
                    summary.created_runs += 1
                else:
                    summary.skipped_duplicates += 1

            db.commit()

    def _process_schedule(
        self,
        db: Session,
        schedule: Schedule,
        tick_now: datetime,
        summary: SchedulerTickResult,
    ) -> None:
        plan = self._plan_schedule_transition(db, schedule, tick_now)
        if plan is None:
            return

        (
            occurrences_to_fire,
            new_status,
            new_is_active,
            new_next_run_at,
            new_last_run_at,
            new_last_error,
            misfire_skipped,
            inactive_job_skipped,
            errored,
        ) = plan

        if errored:
            summary.errored_schedules += 1
        if misfire_skipped:
            summary.skipped_misfires += 1
        if inactive_job_skipped:
            summary.skipped_inactive_jobs += 1

        for occurrence_utc in occurrences_to_fire:
            created = self._insert_pending_run(
                db=db,
                schedule_id=schedule.id,
                job_id=schedule.job_id,
                priority=schedule.priority,
                scheduled_for_utc=occurrence_utc,
            )
            if created:
                summary.created_runs += 1
            else:
                summary.skipped_duplicates += 1

        schedule.status = new_status
        schedule.is_active = new_is_active
        schedule.next_run_at = new_next_run_at
        schedule.last_run_at = new_last_run_at
        schedule.last_error = new_last_error
        db.add(schedule)

    def _plan_schedule_transition(
        self,
        db: Session,
        schedule: Schedule,
        tick_now: datetime,
    ) -> (
        tuple[
            list[datetime],
            ScheduleStatus,
            bool,
            datetime | None,
            datetime | None,
            str | None,
            bool,
            bool,
            bool,
        ]
        | None
    ):
        if schedule.next_run_at is None:
            return None

        due_utc = ensure_utc(schedule.next_run_at)
        job = db.get(Job, schedule.job_id)

        # If the parent job is disabled or not active, do not enqueue a run;
        # advance cron schedules safely so they don't accumulate stale misfires.
        if job is None or not job.is_enabled or job.status != JobStatus.ACTIVE:
            if schedule.schedule_type == ScheduleType.CRON and schedule.cron_expression:
                try:
                    next_future = compute_next_cron_run(
                        schedule.cron_expression,
                        schedule.timezone,
                        tick_now,
                    )
                    return (
                        [],
                        ScheduleStatus.ACTIVE,
                        True,
                        next_future,
                        schedule.last_run_at,
                        None,
                        False,
                        True,
                        False,
                    )
                except (InvalidCronError, InvalidTimezoneError) as exc:
                    return (
                        [],
                        ScheduleStatus.ERROR,
                        False,
                        None,
                        schedule.last_run_at,
                        str(exc),
                        False,
                        True,
                        True,
                    )
            return (
                [],
                ScheduleStatus.PAUSED,
                False,
                schedule.next_run_at,
                schedule.last_run_at,
                "Parent job is disabled or not active.",
                False,
                True,
                False,
            )

        if schedule.schedule_type == ScheduleType.IMMEDIATE:
            return (
                [due_utc],
                ScheduleStatus.COMPLETED,
                False,
                None,
                tick_now,
                None,
                False,
                False,
                False,
            )

        if schedule.schedule_type == ScheduleType.ONCE:
            grace_cutoff = tick_now - timedelta(seconds=schedule.misfire_grace_seconds)
            if due_utc < grace_cutoff and schedule.misfire_policy == MisfirePolicy.SKIP:
                return (
                    [],
                    ScheduleStatus.COMPLETED,
                    False,
                    None,
                    schedule.last_run_at,
                    "Skipped missed one-time schedule per misfire policy.",
                    True,
                    False,
                    False,
                )
            return (
                [due_utc],
                ScheduleStatus.COMPLETED,
                False,
                None,
                tick_now,
                None,
                False,
                False,
                False,
            )

        # CRON schedule
        if not schedule.cron_expression:
            return (
                [],
                ScheduleStatus.ERROR,
                False,
                None,
                schedule.last_run_at,
                "Cron schedule is missing cron_expression.",
                False,
                False,
                True,
            )

        try:
            occurrences, next_future = resolve_due_cron_occurrences(
                cron_expression=schedule.cron_expression,
                timezone_name=schedule.timezone,
                due_at_utc=due_utc,
                now_utc=tick_now,
                misfire_policy=schedule.misfire_policy,
                misfire_grace_seconds=schedule.misfire_grace_seconds,
                max_catchup_runs=self._settings.scheduler_max_catchup_runs,
            )
        except (InvalidCronError, InvalidTimezoneError) as exc:
            logger.error(
                "Disabling schedule due to invalid cron or timezone",
                extra={
                    "schedule_id": str(schedule.id),
                    "cron_expression": schedule.cron_expression,
                    "timezone": schedule.timezone,
                    "error": str(exc),
                },
            )
            return (
                [],
                ScheduleStatus.ERROR,
                False,
                None,
                schedule.last_run_at,
                str(exc),
                False,
                False,
                True,
            )

        last_run_at = tick_now if occurrences else schedule.last_run_at
        misfire_skipped = len(occurrences) == 0
        return (
            occurrences,
            ScheduleStatus.ACTIVE,
            True,
            next_future,
            last_run_at,
            None,
            misfire_skipped,
            False,
            False,
        )

    def _insert_pending_run(
        self,
        *,
        db: Session,
        schedule_id: uuid.UUID,
        job_id: uuid.UUID,
        priority: int,
        scheduled_for_utc: datetime,
    ) -> bool:
        """Insert a PENDING JobRun with deterministic occurrence_id; returns False on duplicate."""
        occurrence_id = build_occurrence_id(schedule_id, scheduled_for_utc)
        job_run = JobRun(
            job_id=job_id,
            schedule_id=schedule_id,
            status=RunStatus.PENDING,
            attempt=1,
            priority=priority,
            occurrence_id=occurrence_id,
            idempotency_key=occurrence_id,
            scheduled_for=ensure_utc(scheduled_for_utc),
        )
        try:
            with db.begin_nested():
                db.add(job_run)
                db.flush()
                enqueue_outbox_event(db, job_run=job_run)
                db.flush()
            return True
        except IntegrityError:
            logger.info(
                "Skipped duplicate scheduled occurrence",
                extra={"occurrence_id": occurrence_id, "schedule_id": str(schedule_id)},
            )
            return False
