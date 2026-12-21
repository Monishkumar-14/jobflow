"""Unit and integration tests for the Phase 3 custom scheduling engine."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models import (
    AuditLog,
    Job,
    JobRun,
    MisfirePolicy,
    PriorityLevel,
    RunStatus,
    Schedule,
    ScheduleStatus,
    ScheduleType,
    User,
    UserRole,
)
from app.scheduler.cron import (
    build_occurrence_id,
    compute_next_cron_run,
    ensure_utc,
)
from app.scheduler.engine import SchedulerEngine


def _make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def _create_job_via_api(client: TestClient, headers: dict[str, str], name: str) -> str:
    resp = client.post(
        "/api/v1/jobs",
        json={"name": name, "job_type": "report_generation", "priority": 5},
        headers=headers,
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_immediate_trigger_endpoint_and_idempotency(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    job_id = _create_job_via_api(client, dev_headers, "trigger-job")

    first = client.post(
        f"/api/v1/jobs/{job_id}/trigger",
        json={"priority_level": "critical", "idempotency_key": "manual-001"},
        headers=dev_headers,
    )
    assert first.status_code == 201
    body = first.json()
    assert body["status"] == "pending"
    assert body["priority"] == 10
    assert body["priority_level"] == "critical"
    assert body["occurrence_id"] == "manual-001"

    duplicate = client.post(
        f"/api/v1/jobs/{job_id}/trigger",
        json={"idempotency_key": "manual-001"},
        headers=dev_headers,
    )
    assert duplicate.status_code == 409

    listing = client.get("/api/v1/job-runs", headers=dev_headers)
    assert listing.status_code == 200
    assert listing.json()["pagination"]["total"] == 1


def test_invalid_cron_and_timezone_rejected_by_api(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    job_id = _create_job_via_api(client, dev_headers, "cron-validation-job")

    bad_syntax = client.post(
        "/api/v1/schedules",
        json={
            "job_id": job_id,
            "schedule_type": "cron",
            "cron_expression": "not-a-cron",
        },
        headers=dev_headers,
    )
    assert bad_syntax.status_code == 422

    bad_field_count = client.post(
        "/api/v1/schedules",
        json={
            "job_id": job_id,
            "schedule_type": "cron",
            "cron_expression": "0 * * *",
        },
        headers=dev_headers,
    )
    assert bad_field_count.status_code == 422

    bad_tz = client.post(
        "/api/v1/schedules",
        json={
            "job_id": job_id,
            "schedule_type": "cron",
            "cron_expression": "0 9 * * *",
            "timezone": "Mars/Olympus_Mons",
        },
        headers=dev_headers,
    )
    assert bad_tz.status_code == 422

    both_priorities = client.post(
        "/api/v1/schedules",
        json={
            "job_id": job_id,
            "schedule_type": "immediate",
            "priority": 5,
            "priority_level": "high",
        },
        headers=dev_headers,
    )
    assert both_priorities.status_code == 422


def test_timezone_conversion_stored_in_utc(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    job_id = _create_job_via_api(client, dev_headers, "tz-job")

    # 10:30 AM IST (UTC+05:30) == 05:00 AM UTC
    resp = client.post(
        "/api/v1/schedules",
        json={
            "job_id": job_id,
            "schedule_type": "once",
            "run_at": "2027-01-15T10:30:00",
            "timezone": "Asia/Kolkata",
            "priority_level": "high",
        },
        headers=dev_headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert ensure_utc(datetime.fromisoformat(data["run_at"])) == datetime(
        2027, 1, 15, 5, 0, tzinfo=UTC
    )
    assert ensure_utc(datetime.fromisoformat(data["next_run_at"])) == datetime(
        2027, 1, 15, 5, 0, tzinfo=UTC
    )
    assert data["priority"] == 8
    assert data["priority_level"] == "high"

    # Verify DST-aware calculation across US/Eastern winter (EST = UTC-5) vs summer (EDT = UTC-4).
    winter = compute_next_cron_run(
        "0 9 * * *",
        "America/New_York",
        datetime(2027, 1, 10, 0, 0, tzinfo=UTC),
    )
    summer = compute_next_cron_run(
        "0 9 * * *",
        "America/New_York",
        datetime(2027, 7, 10, 0, 0, tzinfo=UTC),
    )
    assert winter.hour == 14  # 09:00 EST
    assert summer.hour == 13  # 09:00 EDT


def test_multiple_due_jobs_priority_ordering_and_lifecycle(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    session_factory = _make_session_factory(db_engine)
    now = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)

    created_schedules: dict[str, Schedule] = {}
    for label, prio in [
        ("low", 2),
        ("medium", 5),
        ("high", 8),
        ("critical", 10),
        ("paused-critical", 10),
    ]:
        job = Job(
            owner_id=dev_user.id,
            name=f"job-{label}",
            job_type="noop",
            payload={},
            priority=prio,
        )
        db_session.add(job)
        db_session.flush()

        sched = Schedule(
            job_id=job.id,
            schedule_type=ScheduleType.ONCE,
            status=ScheduleStatus.PAUSED if label == "paused-critical" else ScheduleStatus.ACTIVE,
            is_active=label != "paused-critical",
            priority=prio,
            run_at=now - timedelta(seconds=10),
            next_run_at=now - timedelta(seconds=10),
            timezone="UTC",
            misfire_policy=MisfirePolicy.RUN_ONCE,
        )
        db_session.add(sched)
        db_session.flush()
        created_schedules[label] = sched

    db_session.commit()

    engine = SchedulerEngine(session_factory=session_factory)
    claim_order: list[int] = []
    original_insert = engine._insert_pending_run

    def _recording_insert(**kwargs):
        claim_order.append(kwargs["priority"])
        return original_insert(**kwargs)

    engine._insert_pending_run = _recording_insert  # type: ignore[method-assign]
    result = engine.run_once(now=now)

    assert result.claimed_schedules == 4
    assert result.created_runs == 4
    # Confirm the scheduler actually claimed and inserted in strict priority order.
    assert claim_order == [10, 8, 5, 2]

    runs = list(
        db_session.scalars(
            select(JobRun).order_by(JobRun.priority.desc(), JobRun.created_at.asc())
        ).all()
    )
    assert len(runs) == 4
    assert [r.priority for r in runs] == [10, 8, 5, 2]
    assert all(r.status == RunStatus.PENDING for r in runs)
    assert len({r.occurrence_id for r in runs}) == 4

    # Paused schedule must NOT have fired.
    paused_runs = [r for r in runs if r.schedule_id == created_schedules["paused-critical"].id]
    assert paused_runs == []

    # Completed one-time schedules have is_active=False, next_run_at=None, last_run_at persisted.
    db_session.expire_all()
    crit_sched = db_session.get(Schedule, created_schedules["critical"].id)
    assert crit_sched is not None
    assert crit_sched.status == ScheduleStatus.COMPLETED
    assert crit_sched.is_active is False
    assert crit_sched.next_run_at is None
    assert crit_sched.last_run_at is not None


def test_scheduler_restart_and_duplicate_prevention(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    session_factory = _make_session_factory(db_engine)
    due_at = datetime(2027, 4, 1, 9, 0, tzinfo=UTC)

    job = Job(owner_id=dev_user.id, name="restart-job", job_type="noop", payload={})
    db_session.add(job)
    db_session.flush()

    sched = Schedule(
        job_id=job.id,
        schedule_type=ScheduleType.CRON,
        status=ScheduleStatus.ACTIVE,
        is_active=True,
        priority=5,
        cron_expression="0 * * * *",
        timezone="UTC",
        next_run_at=due_at,
        misfire_policy=MisfirePolicy.SKIP,
    )
    db_session.add(sched)
    db_session.commit()

    # First scheduler instance fires 09:00 occurrence and advances next_run_at to 10:00.
    engine_1 = SchedulerEngine(session_factory=session_factory)
    tick_1 = engine_1.run_once(now=due_at + timedelta(seconds=5))
    assert tick_1.created_runs == 1

    # Simulated restart: brand new SchedulerEngine instance ticks immediately at the same time.
    engine_2 = SchedulerEngine(session_factory=session_factory)
    tick_2 = engine_2.run_once(now=due_at + timedelta(seconds=10))
    assert tick_2.created_runs == 0
    assert tick_2.claimed_schedules == 0

    # Even if next_run_at were forcibly rewound, unique occurrence_id prevents duplicates!
    db_session.expire_all()
    refreshed = db_session.get(Schedule, sched.id)
    assert refreshed is not None
    assert ensure_utc(refreshed.next_run_at) == datetime(2027, 4, 1, 10, 0, tzinfo=UTC)
    refreshed.next_run_at = due_at
    db_session.commit()

    tick_dup = engine_2.run_once(now=due_at + timedelta(seconds=15))
    assert tick_dup.created_runs == 0
    assert tick_dup.skipped_duplicates == 1

    all_runs = list(db_session.scalars(select(JobRun)).all())
    assert len(all_runs) == 1
    assert all_runs[0].occurrence_id == build_occurrence_id(sched.id, due_at)


def test_concurrent_scheduler_instances_claim_once(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    session_factory = _make_session_factory(db_engine)
    due_at = datetime(2027, 5, 1, 12, 0, tzinfo=UTC)

    job = Job(owner_id=dev_user.id, name="race-job", job_type="noop", payload={})
    db_session.add(job)
    db_session.flush()

    sched = Schedule(
        job_id=job.id,
        schedule_type=ScheduleType.CRON,
        status=ScheduleStatus.ACTIVE,
        is_active=True,
        priority=8,
        cron_expression="*/5 * * * *",
        timezone="UTC",
        next_run_at=due_at,
    )
    db_session.add(sched)
    db_session.commit()

    barrier = threading.Barrier(4)

    def _worker(_idx: int) -> int:
        engine = SchedulerEngine(session_factory=session_factory)
        barrier.wait()
        return engine.run_once(now=due_at + timedelta(seconds=1)).created_runs

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, range(4)))

    assert sum(results) == 1
    runs = list(db_session.scalars(select(JobRun)).all())
    assert len(runs) == 1


def test_corrupted_cron_in_db_handled_gracefully(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    session_factory = _make_session_factory(db_engine)
    now = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)

    bad_job = Job(owner_id=dev_user.id, name="bad-cron-job", job_type="noop", payload={})
    good_job = Job(owner_id=dev_user.id, name="good-job", job_type="noop", payload={})
    db_session.add_all([bad_job, good_job])
    db_session.flush()

    bad_sched = Schedule(
        job_id=bad_job.id,
        schedule_type=ScheduleType.CRON,
        status=ScheduleStatus.ACTIVE,
        is_active=True,
        priority=10,
        cron_expression="99 99 99 * *",
        timezone="UTC",
        next_run_at=now - timedelta(seconds=5),
    )
    good_sched = Schedule(
        job_id=good_job.id,
        schedule_type=ScheduleType.ONCE,
        status=ScheduleStatus.ACTIVE,
        is_active=True,
        priority=5,
        run_at=now - timedelta(seconds=5),
        next_run_at=now - timedelta(seconds=5),
        timezone="UTC",
    )
    db_session.add_all([bad_sched, good_sched])
    db_session.commit()

    engine = SchedulerEngine(session_factory=session_factory)
    result = engine.run_once(now=now)

    assert result.errored_schedules == 1
    assert result.created_runs == 1

    db_session.expire_all()
    bad_after = db_session.get(Schedule, bad_sched.id)
    assert bad_after is not None
    assert bad_after.status == ScheduleStatus.ERROR
    assert bad_after.is_active is False
    assert bad_after.last_error is not None


def test_misfire_policies_skip_run_once_and_catch_up(
    db_engine: Engine,
    db_session: Session,
    dev_user: User,
) -> None:
    session_factory = _make_session_factory(db_engine)
    start = datetime(2027, 7, 1, 10, 0, tzinfo=UTC)
    # 5 hours later: missed 10:00, 11:00, 12:00, 13:00, 14:00, 15:00 = 6 ticks
    now = datetime(2027, 7, 1, 15, 30, tzinfo=UTC)

    schedules: dict[str, Schedule] = {}
    for policy in (MisfirePolicy.SKIP, MisfirePolicy.RUN_ONCE, MisfirePolicy.CATCH_UP):
        job = Job(owner_id=dev_user.id, name=f"misfire-{policy.value}", job_type="noop", payload={})
        db_session.add(job)
        db_session.flush()
        sched = Schedule(
            job_id=job.id,
            schedule_type=ScheduleType.CRON,
            status=ScheduleStatus.ACTIVE,
            is_active=True,
            priority=5,
            cron_expression="0 * * * *",
            timezone="UTC",
            misfire_policy=policy,
            misfire_grace_seconds=60,
            next_run_at=start,
        )
        db_session.add(sched)
        db_session.flush()
        schedules[policy.value] = sched
    db_session.commit()

    settings = Settings(scheduler_max_catchup_runs=3)
    engine = SchedulerEngine(session_factory=session_factory, settings=settings)
    engine.run_once(now=now)

    skip_runs = list(
        db_session.scalars(select(JobRun).where(JobRun.schedule_id == schedules["skip"].id)).all()
    )
    run_once_runs = list(
        db_session.scalars(
            select(JobRun).where(JobRun.schedule_id == schedules["run_once"].id)
        ).all()
    )
    catchup_runs = list(
        db_session.scalars(
            select(JobRun).where(JobRun.schedule_id == schedules["catch_up"].id)
        ).all()
    )

    assert len(skip_runs) == 0
    assert len(run_once_runs) == 1
    assert ensure_utc(run_once_runs[0].scheduled_for) == datetime(2027, 7, 1, 15, 0, tzinfo=UTC)
    assert len(catchup_runs) == 3  # Capped at scheduler_max_catchup_runs


def test_schedule_lifecycle_endpoints_and_rbac(
    client: TestClient,
    db_session: Session,
    make_user,
    auth_headers,
) -> None:
    dev = make_user("sched-dev@jobflow.local", role=UserRole.DEVELOPER)
    viewer = make_user("sched-viewer@jobflow.local", role=UserRole.VIEWER)
    dev_h = auth_headers(dev)
    viewer_h = auth_headers(viewer)

    job_id = _create_job_via_api(client, dev_h, "lifecycle-job")
    create_resp = client.post(
        "/api/v1/schedules",
        json={
            "job_id": job_id,
            "schedule_type": "cron",
            "cron_expression": "*/15 * * * *",
            "priority_level": PriorityLevel.HIGH.value,
        },
        headers=dev_h,
    )
    assert create_resp.status_code == 201
    sched_id = create_resp.json()["id"]

    # Viewer cannot pause/create schedules.
    assert client.post(f"/api/v1/schedules/{sched_id}/pause", headers=viewer_h).status_code == 403

    # Pause -> Resume -> Disable -> Enable
    paused = client.post(f"/api/v1/schedules/{sched_id}/pause", headers=dev_h)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert paused.json()["is_active"] is False

    resumed = client.post(f"/api/v1/schedules/{sched_id}/resume", headers=dev_h)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    assert resumed.json()["is_active"] is True
    assert resumed.json()["next_run_at"] is not None

    disabled = client.post(f"/api/v1/schedules/{sched_id}/disable", headers=dev_h)
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
    assert disabled.json()["next_run_at"] is None

    enabled = client.post(f"/api/v1/schedules/{sched_id}/enable", headers=dev_h)
    assert enabled.status_code == 200
    assert enabled.json()["status"] == "active"
    assert enabled.json()["next_run_at"] is not None

    actions = [entry.action for entry in db_session.scalars(select(AuditLog)).all()]
    assert "schedule.pause" in actions
    assert "schedule.resume" in actions
    assert "schedule.disable" in actions
    assert "schedule.enable" in actions

    assert client.delete(f"/api/v1/schedules/{sched_id}", headers=dev_h).status_code == 204


def test_graceful_shutdown_stops_loop(db_engine: Engine) -> None:
    session_factory = _make_session_factory(db_engine)
    settings = Settings(scheduler_poll_interval_seconds=0.1)
    engine = SchedulerEngine(session_factory=session_factory, settings=settings)

    def _stop_soon() -> None:
        engine.stop()

    timer = threading.Timer(0.15, _stop_soon)
    timer.start()
    try:
        # Must exit cleanly without raising.
        engine.register_signal_handlers = lambda: None  # type: ignore[method-assign]
        engine.run_forever()
    finally:
        timer.cancel()

    assert engine.is_stopping is True


def test_postgresql_skip_locked_sql_compiles() -> None:
    stmt = (
        select(Schedule)
        .where(
            Schedule.status == ScheduleStatus.ACTIVE,
            Schedule.is_active.is_(True),
            Schedule.next_run_at.is_not(None),
            Schedule.next_run_at <= datetime(2027, 1, 1, tzinfo=UTC),
        )
        .order_by(Schedule.priority.desc(), Schedule.next_run_at.asc(), Schedule.created_at.asc())
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    compiled = str(stmt.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in compiled
    assert uuid.UUID  # ensures module sanity
