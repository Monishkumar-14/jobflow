"""Integration and unit tests for Phase 4 distributed worker system."""

import queue
import threading
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    ExecutionLog,
    Job,
    JobRun,
    JobType,
    OutboxEvent,
    OutboxStatus,
    RunStatus,
    Schedule,
    ScheduleStatus,
    ScheduleType,
    User,
    UserRole,
    Worker,
    WorkerStatus,
)
from app.scheduler.engine import SchedulerEngine
from app.workers.celery_app import celery_app
from app.workers.dispatcher import OutboxDispatcher, enqueue_outbox_event
from app.workers.executor import execute_job_run
from app.workers.heartbeat import (
    HeartbeatReporter,
    mark_worker_offline,
    register_worker,
    send_heartbeat,
)
from app.workers.queues import PRIORITY_QUEUES, queue_for_priority
from app.workers.registry import task_registry


def _make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def test_celery_configuration_uses_json_utc_and_priority_queues() -> None:
    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.result_serializer == "json"
    assert "json" in celery_app.conf.accept_content
    assert "pickle" not in celery_app.conf.accept_content
    assert celery_app.conf.enable_utc is True
    assert celery_app.conf.timezone == "UTC"
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.worker_prefetch_multiplier == 1
    queue_names = {q.name for q in celery_app.conf.task_queues}
    assert queue_names == set(PRIORITY_QUEUES)


def test_priority_queue_routing() -> None:
    assert queue_for_priority(10) == "critical"
    assert queue_for_priority(9) == "critical"
    assert queue_for_priority(8) == "high"
    assert queue_for_priority(7) == "high"
    assert queue_for_priority(5) == "medium"
    assert queue_for_priority(4) == "medium"
    assert queue_for_priority(2) == "low"
    assert queue_for_priority(1) == "low"


def test_all_five_predefined_handlers_execute_and_persist_results(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    sf = _make_session_factory(db_engine)
    worker = register_worker(
        sf,
        worker_name="handler-test-worker",
        concurrency=2,
        queues=list(PRIORITY_QUEUES),
    )

    cases = [
        (JobType.SAMPLE_REPORT, {"report_name": "q1-sales", "rows": 20, "format": "json"}),
        (JobType.SAMPLE_CSV, {"csv_content": "id,amount\n1,10.5\n2,20.0\n3,\n"}),
        (JobType.CALCULATE_STATS, {"values": [10, 20, 30, 40, 50]}),
        (
            JobType.DATA_BACKUP,
            {"source_dataset": "orders", "destination_bucket": "archive", "chunks": 3},
        ),
        (
            JobType.LONG_RUNNING_COMPUTATION,
            {"iterations": 500, "steps": 3, "step_delay_seconds": 0.0},
        ),
    ]

    for idx, (job_type, payload) in enumerate(cases):
        job = Job(
            owner_id=dev_user.id,
            name=f"safe-job-{idx}",
            job_type=job_type,
            payload=payload,
            priority=5,
        )
        db_session.add(job)
        db_session.flush()
        run = JobRun(
            job_id=job.id,
            status=RunStatus.QUEUED,
            attempt=1,
            priority=5,
            occurrence_id=f"test-{idx}-{uuid.uuid4()}",
            idempotency_key=f"test-{idx}-{uuid.uuid4()}",
        )
        db_session.add(run)
        db_session.commit()

        outcome = execute_job_run(
            job_run_id=run.id,
            worker_name=worker.name,
            worker_id=worker.id,
            session_factory=sf,
            registry=task_registry,
        )
        assert outcome["status"] == RunStatus.COMPLETED.value
        assert outcome["duration_ms"] >= 0
        assert outcome["result"] is not None

        db_session.expire_all()
        persisted = db_session.get(JobRun, run.id)
        assert persisted is not None
        assert persisted.status == RunStatus.COMPLETED
        assert persisted.worker_id == worker.id
        assert persisted.started_at is not None
        assert persisted.completed_at is not None
        assert persisted.duration_ms is not None
        logs = list(
            db_session.scalars(select(ExecutionLog).where(ExecutionLog.job_run_id == run.id)).all()
        )
        assert len(logs) >= 3

    # Spot-check calculated statistics accuracy.
    stats_run = db_session.scalars(
        select(JobRun).join(Job).where(Job.job_type == JobType.CALCULATE_STATS)
    ).one()
    assert stats_run.result is not None
    assert stats_run.result["mean"] == 30.0
    assert stats_run.result["median"] == 30.0
    assert stats_run.result["min"] == 10.0
    assert stats_run.result["max"] == 50.0


def test_invalid_job_parameters_fail_before_execution(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    sf = _make_session_factory(db_engine)
    job = Job(
        owner_id=dev_user.id,
        name="bad-stats-params",
        job_type=JobType.CALCULATE_STATS,
        payload={"values": []},  # violates min_length=1
    )
    db_session.add(job)
    db_session.flush()
    run = JobRun(
        job_id=job.id,
        status=RunStatus.PENDING,
        attempt=1,
        priority=5,
        occurrence_id=f"bad-{uuid.uuid4()}",
        idempotency_key=f"bad-{uuid.uuid4()}",
    )
    db_session.add(run)
    db_session.commit()

    outcome = execute_job_run(
        job_run_id=run.id,
        worker_name="validator-worker",
        session_factory=sf,
    )
    assert outcome["status"] == RunStatus.FAILED.value
    assert "Invalid job parameters" in (outcome["error_message"] or "")

    logs = list(
        db_session.scalars(select(ExecutionLog).where(ExecutionLog.job_run_id == run.id)).all()
    )
    assert any(log.level.value == "error" for log in logs)


def test_outbox_retries_after_broker_failure_without_duplicates(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    sf = _make_session_factory(db_engine)
    now = datetime(2027, 8, 1, 12, 0, tzinfo=UTC)

    job = Job(owner_id=dev_user.id, name="outbox-job", job_type=JobType.NOOP, priority=10)
    db_session.add(job)
    db_session.flush()

    sched = Schedule(
        job_id=job.id,
        schedule_type=ScheduleType.ONCE,
        status=ScheduleStatus.ACTIVE,
        is_active=True,
        priority=10,
        run_at=now - timedelta(seconds=5),
        next_run_at=now - timedelta(seconds=5),
        timezone="UTC",
    )
    db_session.add(sched)
    db_session.commit()

    # Scheduler writes PENDING JobRun + PENDING OutboxEvent atomically.
    SchedulerEngine(session_factory=sf).run_once(now=now)
    event = db_session.scalars(select(OutboxEvent)).one()
    assert event.status == OutboxStatus.PENDING
    assert event.queue_name == "critical"

    # Simulated broker outage: publish fails, event remains PENDING with incremented attempts.
    def _failing_publisher(_run_id: str, _queue: str, _prio: int, _timeout: int) -> str:
        raise ConnectionError("Redis temporarily unavailable")

    fail_res = OutboxDispatcher(
        session_factory=sf,
        publisher=_failing_publisher,
    ).dispatch_pending()
    assert fail_res.failed == 1
    assert fail_res.published == 0

    db_session.expire_all()
    event_after_fail = db_session.get(OutboxEvent, event.id)
    assert event_after_fail is not None
    assert event_after_fail.status == OutboxStatus.PENDING
    assert event_after_fail.attempts == 1
    assert "Redis temporarily unavailable" in (event_after_fail.last_error or "")

    # Broker recovers: second dispatch publishes and moves JobRun PENDING -> QUEUED.
    published_calls: list[tuple[str, str, int]] = []

    def _ok_publisher(run_id: str, q_name: str, prio: int, _timeout: int) -> str:
        published_calls.append((run_id, q_name, prio))
        return f"celery-{uuid.uuid4()}"

    ok_res = OutboxDispatcher(
        session_factory=sf,
        publisher=_ok_publisher,
    ).dispatch_pending()
    assert ok_res.published == 1
    assert len(published_calls) == 1
    assert published_calls[0][1] == "critical"

    db_session.expire_all()
    run = db_session.get(JobRun, event.job_run_id)
    assert run is not None
    assert run.status == RunStatus.QUEUED
    assert run.celery_task_id is not None
    assert run.queued_at is not None

    # Flushing again is a no-op (no duplicate publish).
    noop_res = OutboxDispatcher(
        session_factory=sf,
        publisher=_ok_publisher,
    ).dispatch_pending()
    assert noop_res.attempted == 0


def test_worker_heartbeats_monitoring_api_and_cancellation(
    client: TestClient,
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
    dev_headers: dict[str, str],
    make_user,
    auth_headers,
) -> None:
    sf = _make_session_factory(db_engine)
    worker = register_worker(
        sf,
        worker_name="worker-monitor-1",
        concurrency=2,
        queues=["critical", "high", "medium", "low"],
    )
    assert worker.status == WorkerStatus.IDLE

    busy = send_heartbeat(sf, worker_id=worker.id, active_tasks=1)
    assert busy is not None and busy.status == WorkerStatus.BUSY

    reporter = HeartbeatReporter(session_factory=sf, worker_id=worker.id, interval_seconds=0.05)
    reporter.start()
    reporter.stop()

    workers_resp = client.get("/api/v1/workers", headers=dev_headers)
    assert workers_resp.status_code == 200
    items = workers_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == "worker-monitor-1"
    assert items[0]["seconds_since_heartbeat"] is not None

    detail_resp = client.get(f"/api/v1/workers/{worker.id}", headers=dev_headers)
    assert detail_resp.status_code == 200

    mark_worker_offline(sf, worker_id=worker.id)
    offline_resp = client.get(f"/api/v1/workers/{worker.id}", headers=dev_headers)
    assert offline_resp.json()["status"] == "offline"

    # Trigger job -> cancel PENDING run -> verify CANCELLED & RBAC.
    job_resp = client.post(
        "/api/v1/jobs",
        json={"name": "cancel-target", "job_type": "sample_report"},
        headers=dev_headers,
    )
    assert job_resp.status_code == 201
    run_resp = client.post(
        f"/api/v1/jobs/{job_resp.json()['id']}/trigger",
        headers=dev_headers,
    )
    assert run_resp.status_code == 201
    run_id = run_resp.json()["id"]

    viewer = make_user("viewer-cancel@jobflow.local", role=UserRole.VIEWER)
    assert (
        client.post(f"/api/v1/job-runs/{run_id}/cancel", headers=auth_headers(viewer)).status_code
        == 403
    )

    cancel_resp = client.post(f"/api/v1/job-runs/{run_id}/cancel", headers=dev_headers)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"
    assert cancel_resp.json()["cancelled_at"] is not None

    # Cancelling again returns 409.
    assert client.post(f"/api/v1/job-runs/{run_id}/cancel", headers=dev_headers).status_code == 409

    # Logs endpoint returns structured list (empty before execution).
    logs_resp = client.get(f"/api/v1/job-runs/{run_id}/logs", headers=dev_headers)
    assert logs_resp.status_code == 200
    assert logs_resp.json()["pagination"]["total"] == 0


def test_100_jobs_distributed_across_three_workers(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    """Submit 100 jobs, dispatch via OutboxDispatcher, execute across 3 independent workers."""
    sf = _make_session_factory(db_engine)

    # Register 3 independent workers.
    workers = [
        register_worker(
            sf,
            worker_name=f"worker-{idx}",
            concurrency=1,
            queues=list(PRIORITY_QUEUES),
        )
        for idx in (1, 2, 3)
    ]

    # Create 100 jobs and pending runs + outbox events.
    priorities = [10, 8, 5, 2]
    for i in range(100):
        job = Job(
            owner_id=dev_user.id,
            name=f"batch-job-{i:03d}",
            job_type=JobType.SAMPLE_REPORT,
            payload={"report_name": f"report-{i:03d}", "rows": 10, "format": "summary"},
            priority=priorities[i % 4],
        )
        db_session.add(job)
        db_session.flush()
        run = JobRun(
            job_id=job.id,
            status=RunStatus.PENDING,
            attempt=1,
            priority=job.priority,
            occurrence_id=f"batch-{i:03d}",
            idempotency_key=f"batch-{i:03d}",
        )
        db_session.add(run)
        db_session.flush()
        enqueue_outbox_event(db_session, job_run=run)
    db_session.commit()

    # In-memory priority broker queue standing in for Redis in this isolated unit test.
    broker_queue: queue.Queue[str] = queue.Queue()

    def _enqueue_to_broker(run_id: str, _q: str, _p: int, _t: int) -> str:
        broker_queue.put(run_id)
        return f"task-{uuid.uuid4()}"

    dispatch = OutboxDispatcher(session_factory=sf, publisher=_enqueue_to_broker).dispatch_pending(
        batch_size=200
    )
    assert dispatch.published == 100
    assert broker_queue.qsize() == 100

    # Spin up 3 concurrent worker threads pulling from the shared queue.
    def _run_worker(worker: Worker) -> None:
        while True:
            try:
                run_id_str = broker_queue.get_nowait()
            except queue.Empty:
                return
            execute_job_run(
                job_run_id=uuid.UUID(run_id_str),
                worker_name=worker.name,
                worker_id=worker.id,
                session_factory=sf,
            )
            broker_queue.task_done()

    threads = [threading.Thread(target=_run_worker, args=(w,)) for w in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    db_session.expire_all()
    all_runs = list(db_session.scalars(select(JobRun)).all())
    assert len(all_runs) == 100
    assert all(r.status == RunStatus.COMPLETED for r in all_runs)
    assert all(r.result is not None and r.duration_ms is not None for r in all_runs)

    distribution = Counter(r.worker_id for r in all_runs)
    worker_id_to_name = {w.id: w.name for w in workers}
    named_dist = {worker_id_to_name[wid]: count for wid, count in distribution.items()}
    print(f"100-job distribution across 3 workers: {named_dist}")

    # Every one of the 3 workers must have executed jobs.
    assert len(distribution) == 3
    assert sum(distribution.values()) == 100
