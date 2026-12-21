"""Phase 9 unit, security hardening, and end-to-end critical-workflow tests."""

import random
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.rate_limit import SlidingWindowRateLimiter
from app.models import (
    DeadLetterJob,
    DeadLetterStatus,
    Job,
    JobAccess,
    JobRun,
    JobType,
    RecoveryEvent,
    RunStatus,
    UserRole,
)
from app.recovery.backoff import compute_backoff_seconds
from app.workers.executor import execute_job_run
from app.workers.heartbeat import register_worker
from app.workflows.dag import InvalidDAGError, compute_auto_layout, validate_and_sort_dag


def _sf(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


# --- Unit tests ---


def test_backoff_caps_and_jitter_bounds() -> None:
    assert compute_backoff_seconds(0, base_delay_seconds=5.0, jitter_ratio=0.0) == 5.0
    assert compute_backoff_seconds(1, base_delay_seconds=5.0, jitter_ratio=0.0) == 5.0
    assert compute_backoff_seconds(2, base_delay_seconds=5.0, jitter_ratio=0.0) == 10.0
    assert compute_backoff_seconds(3, base_delay_seconds=5.0, jitter_ratio=0.0) == 20.0
    assert compute_backoff_seconds(20, base_delay_seconds=5.0, max_delay_seconds=60.0) == 60.0

    rng = random.Random(42)
    val = compute_backoff_seconds(
        2,
        base_delay_seconds=5.0,
        multiplier=2.0,
        max_delay_seconds=300.0,
        jitter_ratio=0.2,
        rng=rng,
    )
    assert 10.0 <= val <= 12.0


def test_dag_validation_edge_cases_and_auto_layout() -> None:
    with pytest.raises(InvalidDAGError, match="blank"):
        validate_and_sort_dag(["  "], [])

    with pytest.raises(InvalidDAGError, match="Duplicate workflow node_key"):
        validate_and_sort_dag(["a", "a"], [])

    with pytest.raises(InvalidDAGError, match="unknown parent"):
        validate_and_sort_dag(["a"], [("missing", "a")])

    with pytest.raises(InvalidDAGError, match="unknown child"):
        validate_and_sort_dag(["a"], [("a", "missing")])

    with pytest.raises(InvalidDAGError, match="Duplicate dependency edge"):
        validate_and_sort_dag(["a", "b"], [("a", "b"), ("a", "b")])

    order, levels = validate_and_sort_dag(
        ["extract", "load", "t1", "t2"],
        [
            ("extract", "t1"),
            ("extract", "t2"),
            ("t1", "load"),
            ("t2", "load"),
        ],
    )
    assert order == ["extract", "t1", "t2", "load"]
    assert levels == [["extract"], ["t1", "t2"], ["load"]]
    layout = compute_auto_layout(levels)
    assert layout["extract"][0] < layout["t1"][0] < layout["load"][0]


def test_rate_limiter_prunes_stale_keys_under_churn() -> None:
    limiter = SlidingWindowRateLimiter(max_keys=5)
    for i in range(10):
        limiter.check(f"ip-{i}", max_attempts=5, window_seconds=1)
    assert len(limiter._events) == 10
    # Force expiry window=0 so next call prunes stale keys cleanly.
    limiter.check("fresh-ip", max_attempts=5, window_seconds=0)
    assert "fresh-ip" in limiter._events
    assert len(limiter._events) <= 2


# --- Security & RBAC hardening tests ---


def test_security_headers_and_prometheus_404_cardinality_protection(client: TestClient) -> None:
    missing_a = client.get("/definitely-not-a-route-11111")
    missing_b = client.get("/definitely-not-a-route-22222")
    assert missing_a.status_code == 404
    assert missing_b.status_code == 404
    assert missing_a.headers["X-Content-Type-Options"] == "nosniff"
    assert missing_a.headers["X-Frame-Options"] == "DENY"
    assert missing_a.headers["Referrer-Policy"] == "no-referrer"
    assert "Permissions-Policy" in missing_a.headers

    prom = client.get("/metrics")
    assert prom.status_code == 200
    body = prom.text
    assert 'path_template="__unmatched__"' in body
    assert "definitely-not-a-route-11111" not in body
    assert "definitely-not-a-route-22222" not in body


def test_viewer_grant_scoped_recovery_and_dlq_visibility(
    client: TestClient,
    db_session: Session,
    dev_user,
    make_user,
    auth_headers,
) -> None:
    viewer_with_grant = make_user("viewer-grant@jobflow.local", role=UserRole.VIEWER)
    viewer_without_grant = make_user("viewer-no-grant@jobflow.local", role=UserRole.VIEWER)

    job = Job(owner_id=dev_user.id, name="grant-job", job_type=JobType.NOOP)
    db_session.add(job)
    db_session.flush()

    run = JobRun(job_id=job.id, status=RunStatus.FAILED, attempt=1, priority=5)
    db_session.add(run)
    db_session.flush()

    dlq = DeadLetterJob(
        job_run_id=run.id,
        job_id=job.id,
        failure_kind="permanent",
        attempts=1,
        error_message="Permanent boom",
        status=DeadLetterStatus.UNRESOLVED,
    )
    ev = RecoveryEvent(
        event_type="dead_lettered",
        job_run_id=run.id,
        attempt=1,
        reason="Permanent boom",
    )
    db_session.add_all([dlq, ev, JobAccess(job_id=job.id, user_id=viewer_with_grant.id)])
    db_session.commit()

    # Viewer WITH grant can read DLQ and recovery events, but cannot mutate/retry.
    dlq_ok = client.get("/api/v1/dead-letter-jobs", headers=auth_headers(viewer_with_grant))
    assert dlq_ok.status_code == 200
    assert dlq_ok.json()["pagination"]["total"] == 1

    ev_ok = client.get("/api/v1/recovery-events", headers=auth_headers(viewer_with_grant))
    assert ev_ok.status_code == 200
    assert ev_ok.json()["pagination"]["total"] == 1

    retry_denied = client.post(
        f"/api/v1/dead-letter-jobs/{dlq.id}/retry",
        headers=auth_headers(viewer_with_grant),
    )
    assert retry_denied.status_code == 403

    # Viewer WITHOUT grant sees zero entries.
    dlq_none = client.get("/api/v1/dead-letter-jobs", headers=auth_headers(viewer_without_grant))
    assert dlq_none.status_code == 200
    assert dlq_none.json()["pagination"]["total"] == 0

    ev_none = client.get("/api/v1/recovery-events", headers=auth_headers(viewer_without_grant))
    assert ev_none.status_code == 200
    assert ev_none.json()["pagination"]["total"] == 0


# --- End-to-End critical workflow test ---


def test_e2e_register_login_dag_execute_and_observe(
    client: TestClient,
    db_engine: Engine,
    db_session: Session,
) -> None:
    """Walk the critical user journey from registration through DAG execution & telemetry."""
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "e2e@example.com",
            "full_name": "E2E Engineer",
            "password": "StrongPassword!123",
            "role": "developer",
        },
    )
    assert reg.status_code == 201

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "e2e@example.com", "password": "StrongPassword!123"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Create two allowlisted jobs forming a linear DAG: report -> backup
    j1 = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "name": "e2e-report",
            "job_type": "sample_report",
            "priority": 8,
            "payload": {"report_name": "e2e-daily", "rows": 25, "format": "summary"},
        },
    )
    j2 = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "name": "e2e-backup",
            "job_type": "data_backup",
            "priority": 7,
            "payload": {"source_dataset": "e2e_ds", "record_count": 100, "chunks": 2},
        },
    )
    assert j1.status_code == 201 and j2.status_code == 201

    wf = client.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "e2e-pipeline",
            "nodes": [
                {"node_key": "generate", "job_id": j1.json()["id"], "label": "Generate Report"},
                {"node_key": "archive", "job_id": j2.json()["id"], "label": "Archive Backup"},
            ],
            "dependencies": [
                {"parent_node_key": "generate", "child_node_key": "archive"},
            ],
        },
    )
    assert wf.status_code == 201
    wf_id = wf.json()["id"]

    triggered = client.post(f"/api/v1/workflows/{wf_id}/run", headers=headers)
    assert triggered.status_code == 201
    wf_run_id = triggered.json()["id"]

    # Simulate worker execution of root node, then newly unlocked child node.
    sf = _sf(db_engine)
    register_worker(sf, worker_name="e2e-worker-1", concurrency=2, queues=["high", "medium"])

    def _next_pending_run() -> uuid.UUID | None:
        with sf() as s:
            r = s.query(JobRun).filter(JobRun.status == RunStatus.PENDING).first()
            return r.id if r else None

    completed_count = 0
    for _ in range(4):
        next_id = _next_pending_run()
        if next_id is None:
            break
        res = execute_job_run(job_run_id=next_id, worker_name="e2e-worker-1", session_factory=sf)
        assert res["status"] == RunStatus.COMPLETED.value
        completed_count += 1

    assert completed_count == 2
    db_session.expire_all()

    wf_status = client.get(f"/api/v1/workflow-runs/{wf_run_id}", headers=headers)
    assert wf_status.status_code == 200
    assert wf_status.json()["status"] == "completed"
    assert len(wf_status.json()["graph"]["nodes"]) == 2
    assert len(wf_status.json()["graph"]["edges"]) == 1

    summary = client.get("/api/v1/metrics/summary", headers=headers)
    assert summary.status_code == 200
    data = summary.json()
    assert data["total_jobs"] == 2
    assert data["completed_runs"] == 2
    assert data["success_rate_pct"] == 100.0
    assert data["workers"]["total"] == 1

    workers = client.get("/api/v1/workers", headers=headers)
    assert workers.status_code == 200
    assert workers.json()["items"][0]["name"] == "e2e-worker-1"

    with client.stream("GET", "/api/v1/stream/events?max_events=1", headers=headers) as sse:
        assert sse.status_code == 200
        raw = "".join(sse.iter_text())
    assert "event: metrics" in raw
    assert '"completed_runs": 2' in raw
