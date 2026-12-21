"""Failure simulation tests for Phase 6 fault tolerance, retries, DLQ, and recovery."""

import random
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models import (
    DeadLetterJob,
    DeadLetterStatus,
    Job,
    JobRun,
    JobType,
    OutboxEvent,
    OutboxStatus,
    RecoveryEvent,
    RunStatus,
    Worker,
    WorkerStatus,
)
from app.recovery.backoff import compute_backoff_seconds
from app.recovery.service import RecoveryService
from app.scheduler.engine import SchedulerEngine
from app.workers.dispatcher import OutboxDispatcher, enqueue_outbox_event
from app.workers.executor import execute_job_run
from app.workers.handlers import (
    ExecutionContext,
    GenericSafeParams,
    PermanentJobError,
    RetryableJobError,
)
from app.workers.heartbeat import register_worker
from app.workers.registry import TaskHandlerRegistry


def _sf(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def test_exponential_backoff_with_jitter() -> None:
    assert compute_backoff_seconds(1, base_delay_seconds=5, jitter_ratio=0) == 5.0
    assert compute_backoff_seconds(2, base_delay_seconds=5, jitter_ratio=0) == 10.0
    assert compute_backoff_seconds(3, base_delay_seconds=5, jitter_ratio=0) == 20.0
    assert (
        compute_backoff_seconds(10, base_delay_seconds=5, max_delay_seconds=60, jitter_ratio=0)
        == 60.0
    )

    rng = random.Random(42)
    with_jitter = compute_backoff_seconds(
        2,
        base_delay_seconds=5,
        multiplier=2,
        max_delay_seconds=60,
        jitter_ratio=0.2,
        rng=rng,
    )
    assert 10.0 <= with_jitter <= 12.0


def test_retry_limit_exceeded_and_permanent_failure_go_to_dlq(
    db_engine: Engine,
    db_session: Session,
    dev_user,
) -> None:
    sf = _sf(db_engine)
    registry = TaskHandlerRegistry()

    def _always_transient(_p: GenericSafeParams, _ctx: ExecutionContext):
        raise RetryableJobError("Upstream service 503")

    def _always_permanent(_p: GenericSafeParams, _ctx: ExecutionContext):
        raise PermanentJobError("Invalid API key configured")

    registry.register(
        JobType.DATA_SYNC,
        params_model=GenericSafeParams,
        handler=_always_transient,
        description="Transient failure test",
    )
    registry.register(
        JobType.HTTP_REQUEST,
        params_model=GenericSafeParams,
        handler=_always_permanent,
        description="Permanent failure test",
    )

    # 1. Retryable job with max_retries=2: attempt 1 -> RETRYING, 2 -> RETRYING, 3 -> FAILED + DLQ
    retry_job = Job(
        owner_id=dev_user.id,
        name="flaky-sync",
        job_type=JobType.DATA_SYNC,
        max_retries=2,
        retry_delay_seconds=5,
    )
    perm_job = Job(
        owner_id=dev_user.id,
        name="perm-fail",
        job_type=JobType.HTTP_REQUEST,
        max_retries=3,
        retry_delay_seconds=5,
    )
    db_session.add_all([retry_job, perm_job])
    db_session.flush()

    retry_run = JobRun(job_id=retry_job.id, status=RunStatus.PENDING, attempt=1, priority=5)
    perm_run = JobRun(job_id=perm_job.id, status=RunStatus.PENDING, attempt=1, priority=5)
    db_session.add_all([retry_run, perm_run])
    db_session.commit()

    recovery = RecoveryService(
        session_factory=sf,
        settings=Settings(retry_jitter_ratio=0.0),
    )

    # Attempt 1 fails -> RETRYING (~5s backoff)
    out_1 = execute_job_run(
        job_run_id=retry_run.id,
        worker_name="w1",
        session_factory=sf,
        registry=registry,
        settings=Settings(retry_jitter_ratio=0.0),
    )
    assert out_1["status"] == RunStatus.RETRYING.value
    assert out_1["dead_lettered"] is False

    # Fast-forward past next_retry_at -> RecoveryService dispatches attempt 2
    recovery.run_cycle(now=datetime.now(UTC) + timedelta(seconds=30))
    out_2 = execute_job_run(
        job_run_id=retry_run.id,
        worker_name="w2",
        session_factory=sf,
        registry=registry,
        settings=Settings(retry_jitter_ratio=0.0),
    )
    assert out_2["status"] == RunStatus.RETRYING.value

    # Attempt 3 exhausts max_retries=2 -> FAILED + DeadLetterJob
    recovery.run_cycle(now=datetime.now(UTC) + timedelta(seconds=60))
    out_3 = execute_job_run(
        job_run_id=retry_run.id,
        worker_name="w3",
        session_factory=sf,
        registry=registry,
        settings=Settings(retry_jitter_ratio=0.0),
    )
    assert out_3["status"] == RunStatus.FAILED.value
    assert out_3["dead_lettered"] is True

    # 2. Permanent failure skips retries immediately and goes straight to DLQ
    perm_out = execute_job_run(
        job_run_id=perm_run.id,
        worker_name="w1",
        session_factory=sf,
        registry=registry,
    )
    assert perm_out["status"] == RunStatus.FAILED.value
    assert perm_out["dead_lettered"] is True

    dlq_entries = list(db_session.scalars(select(DeadLetterJob)).all())
    assert len(dlq_entries) == 2
    kinds = {entry.failure_kind for entry in dlq_entries}
    assert kinds == {"retryable_exhausted", "permanent"}


def test_worker_crash_recovery_and_reassignment_to_healthy_worker(
    db_engine: Engine,
    db_session: Session,
    dev_user,
) -> None:
    sf = _sf(db_engine)
    now = datetime.now(UTC)

    crashed_worker = register_worker(
        sf,
        worker_name="worker-crash",
        concurrency=1,
        queues=["medium"],
    )
    healthy_worker = register_worker(
        sf,
        worker_name="worker-healthy",
        concurrency=1,
        queues=["medium"],
    )
    # Simulate worker-crash stopped sending heartbeats 2 minutes ago.
    cw = db_session.get(Worker, crashed_worker.id)
    assert cw is not None
    cw.last_heartbeat_at = now - timedelta(seconds=120)
    cw.status = WorkerStatus.BUSY
    cw.active_tasks = 1
    db_session.commit()

    job = Job(
        owner_id=dev_user.id,
        name="crash-recovery-job",
        job_type=JobType.SAMPLE_REPORT,
        payload={"rows": 5},
        max_retries=2,
    )
    db_session.add(job)
    db_session.flush()

    orphaned_run = JobRun(
        job_id=job.id,
        status=RunStatus.RUNNING,
        attempt=1,
        priority=5,
        worker_id=crashed_worker.id,
        lease_owner_worker_id=crashed_worker.id,
        lease_expires_at=now - timedelta(seconds=10),
        started_at=now - timedelta(seconds=70),
    )
    db_session.add(orphaned_run)
    db_session.commit()

    # Fresh RecoveryService simulates scheduler restart detecting crash & recovering lease.
    recovery = RecoveryService(
        session_factory=sf,
        settings=Settings(worker_heartbeat_timeout_seconds=30.0),
    )
    cycle = recovery.run_cycle(now=now)
    assert cycle.dead_workers_marked == 1
    assert cycle.orphaned_runs_recovered == 1

    db_session.expire_all()
    cw_after = db_session.get(Worker, crashed_worker.id)
    assert cw_after is not None and cw_after.status == WorkerStatus.OFFLINE

    run_after = db_session.get(JobRun, orphaned_run.id)
    assert run_after is not None
    assert run_after.status == RunStatus.PENDING
    assert run_after.attempt == 2
    assert run_after.lease_owner_worker_id is None

    # Outbox event created for healthy reassignment!
    outbox = db_session.scalar(select(OutboxEvent).where(OutboxEvent.job_run_id == orphaned_run.id))
    assert outbox is not None and outbox.status == OutboxStatus.PENDING

    # Healthy worker picks up and completes the recovered run.
    res = execute_job_run(
        job_run_id=orphaned_run.id,
        worker_name=healthy_worker.name,
        worker_id=healthy_worker.id,
        session_factory=sf,
    )
    assert res["status"] == RunStatus.COMPLETED.value


def test_duplicate_message_delivery_is_safely_ignored(
    db_engine: Engine,
    db_session: Session,
    dev_user,
) -> None:
    sf = _sf(db_engine)
    job = Job(owner_id=dev_user.id, name="dup-msg-job", job_type=JobType.NOOP)
    db_session.add(job)
    db_session.flush()
    run = JobRun(job_id=job.id, status=RunStatus.QUEUED, attempt=1, priority=5)
    db_session.add(run)
    db_session.commit()

    first = execute_job_run(job_run_id=run.id, worker_name="w1", session_factory=sf)
    duplicate = execute_job_run(job_run_id=run.id, worker_name="w2", session_factory=sf)

    assert first["status"] == RunStatus.COMPLETED.value
    assert duplicate["skipped"] is True

    events = list(
        db_session.scalars(
            select(RecoveryEvent).where(
                RecoveryEvent.job_run_id == run.id,
                RecoveryEvent.event_type == "duplicate_delivery_ignored",
            )
        ).all()
    )
    assert len(events) == 1


def test_job_execution_timeout_triggers_retry_and_dlq(
    db_engine: Engine,
    db_session: Session,
    dev_user,
) -> None:
    sf = _sf(db_engine)
    registry = TaskHandlerRegistry()

    def _slow_handler(_p: GenericSafeParams, ctx: ExecutionContext):
        time.sleep(0.05)
        ctx.check_control_signals()
        return {"ok": True}

    registry.register(
        JobType.LONG_RUNNING_COMPUTATION,
        params_model=GenericSafeParams,
        handler=_slow_handler,
        description="Timeout test handler",
    )

    job = Job(
        owner_id=dev_user.id,
        name="timeout-job",
        job_type=JobType.LONG_RUNNING_COMPUTATION,
        timeout_seconds=1,
        max_retries=0,
    )
    db_session.add(job)
    db_session.flush()
    run = JobRun(job_id=job.id, status=RunStatus.QUEUED, attempt=1, priority=5)
    db_session.add(run)
    db_session.commit()

    # Force cooperative timeout by advancing the monotonic clock inside handlers.
    import app.workers.handlers as handlers_mod

    orig_mono = handlers_mod.time.monotonic
    handlers_mod.time.monotonic = lambda: orig_mono() + 10.0
    try:
        out = execute_job_run(
            job_run_id=run.id,
            worker_name="w-timeout",
            session_factory=sf,
            registry=registry,
        )
    finally:
        handlers_mod.time.monotonic = orig_mono

    assert out["status"] == RunStatus.TIMED_OUT.value
    assert out["dead_lettered"] is True


def test_redis_outage_and_db_failure_resilience(
    db_engine: Engine,
    db_session: Session,
    dev_user,
) -> None:
    sf = _sf(db_engine)
    job = Job(owner_id=dev_user.id, name="redis-outage-job", job_type=JobType.NOOP)
    db_session.add(job)
    db_session.flush()
    run = JobRun(job_id=job.id, status=RunStatus.PENDING, attempt=1, priority=5)
    db_session.add(run)
    db_session.flush()
    enqueue_outbox_event(db_session, job_run=run)
    db_session.commit()

    # 1. Redis down -> outbox preserves event as PENDING
    def _redis_down(_r: str, _q: str, _p: int, _t: int) -> str:
        raise ConnectionError("Redis connection refused")

    res_down = OutboxDispatcher(session_factory=sf, publisher=_redis_down).dispatch_pending()
    assert res_down.failed == 1

    # 2. Redis recovers -> published safely
    res_up = OutboxDispatcher(
        session_factory=sf,
        publisher=lambda _r, _q, _p, _t: f"tid-{uuid.uuid4()}",
    ).dispatch_pending()
    assert res_up.published == 1

    # 3. Simulated DB connection failure inside SchedulerEngine loop does not crash process.
    settings = Settings(
        scheduler_poll_interval_seconds=0.1,
        outbox_dispatch_enabled=False,
        recovery_enabled=False,
    )
    engine = SchedulerEngine(session_factory=sf, settings=settings)
    engine.register_signal_handlers = lambda: None  # type: ignore[method-assign]
    attempts = {"count": 0}

    def _flaky_run_once(**_kw):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise OperationalError("SELECT 1", {}, Exception("DB dropped"))
        engine.stop()
        from app.scheduler.engine import SchedulerTickResult

        return SchedulerTickResult()

    engine.run_once = _flaky_run_once  # type: ignore[method-assign]
    timer = threading.Timer(1.0, engine.stop)
    timer.start()
    try:
        engine.run_forever()
    finally:
        timer.cancel()

    assert attempts["count"] >= 2


def test_manual_retry_dlq_and_recovery_events_apis(
    client: TestClient,
    db_engine: Engine,
    db_session: Session,
    dev_headers: dict[str, str],
) -> None:
    sf = _sf(db_engine)
    job_resp = client.post(
        "/api/v1/jobs",
        json={
            "name": "dlq-api-job",
            "job_type": "calculate_stats",
            "payload": {"values": []},  # triggers permanent validation failure
        },
        headers=dev_headers,
    )
    job_id = job_resp.json()["id"]
    run_resp = client.post(f"/api/v1/jobs/{job_id}/trigger", headers=dev_headers)
    run_id = uuid.UUID(run_resp.json()["id"])

    execute_job_run(job_run_id=run_id, worker_name="w1", session_factory=sf)

    # DLQ lists the failed run
    dlq_list = client.get("/api/v1/dead-letter-jobs", headers=dev_headers)
    assert dlq_list.status_code == 200
    assert dlq_list.json()["pagination"]["total"] == 1
    dlq_id = dlq_list.json()["items"][0]["id"]

    # Manual retry via DLQ endpoint requeues run and marks DLQ resolved as 'requeued'
    retry_resp = client.post(f"/api/v1/dead-letter-jobs/{dlq_id}/retry", headers=dev_headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "pending"
    assert retry_resp.json()["attempt"] == 2

    dlq_after = db_session.get(DeadLetterJob, uuid.UUID(dlq_id))
    assert dlq_after is not None and dlq_after.status == DeadLetterStatus.REQUEUED

    # Duplicate retry on already-requeued DLQ entry returns 409
    assert (
        client.post(f"/api/v1/dead-letter-jobs/{dlq_id}/retry", headers=dev_headers).status_code
        == 409
    )

    # Recovery events API exposes recorded events
    events_resp = client.get("/api/v1/recovery-events", headers=dev_headers)
    assert events_resp.status_code == 200
    event_types = {e["event_type"] for e in events_resp.json()["items"]}
    assert "dead_lettered" in event_types
    assert "manual_retry" in event_types
