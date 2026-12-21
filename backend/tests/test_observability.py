"""Tests for Phase 8 observability: probes, Prometheus metrics, redaction, and SSE."""

import json
import logging
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import JsonLogFormatter, job_run_id_ctx, request_id_ctx
from app.models import Job, JobRun, JobType, RunStatus, UserRole
from app.workers.executor import execute_job_run
from app.workers.heartbeat import register_worker


def _sf(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def test_liveness_and_readiness_probes(client: TestClient, monkeypatch) -> None:
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["checks"]["database"]["status"] == "connected"

    monkeypatch.setattr(
        "app.api.v1.health.check_database_connection",
        lambda _db: (False, None, "Database connection failed."),
    )
    not_ready = client.get("/health/ready")
    assert not_ready.status_code == 503
    assert not_ready.json()["status"] == "not_ready"


def test_structured_json_logging_redacts_secrets_and_adds_correlation_ids() -> None:
    formatter = JsonLogFormatter()
    req_tok = request_id_ctx.set("req-abc-123")
    run_tok = job_run_id_ctx.set("run-xyz-789")
    try:
        record = logging.LogRecord(
            name="jobflow.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Processing event",
            args=(),
            exc_info=None,
        )
        record.password = "super-secret-password"
        record.payload = {"api_key": "sk-1234", "safe": "ok"}
        output = json.loads(formatter.format(record))
    finally:
        request_id_ctx.reset(req_tok)
        job_run_id_ctx.reset(run_tok)

    assert output["request_id"] == "req-abc-123"
    assert output["job_run_id"] == "run-xyz-789"
    assert output["password"] == "[REDACTED]"
    assert output["payload"]["api_key"] == "[REDACTED]"
    assert output["payload"]["safe"] == "ok"


def test_prometheus_metrics_and_summary_endpoint(
    client: TestClient,
    db_engine: Engine,
    db_session: Session,
    dev_user,
    dev_headers: dict[str, str],
    monkeypatch,
) -> None:
    sf = _sf(db_engine)
    register_worker(sf, worker_name="obs-worker-1", concurrency=2, queues=["medium"])
    job = Job(owner_id=dev_user.id, name="obs-job", job_type=JobType.SAMPLE_REPORT, priority=8)
    db_session.add(job)
    db_session.flush()
    run = JobRun(job_id=job.id, status=RunStatus.PENDING, attempt=1, priority=8)
    db_session.add(run)
    db_session.commit()

    exec_res = execute_job_run(job_run_id=run.id, worker_name="obs-worker-1", session_factory=sf)
    assert exec_res["status"] == RunStatus.COMPLETED.value
    # Ensure the test's overridden db_session does not serve stale cached JobRun rows.
    db_session.expire_all()

    # Metrics summary API requires authentication.
    assert client.get("/api/v1/metrics/summary").status_code == 401

    summary_resp = client.get("/api/v1/metrics/summary", headers=dev_headers)
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["total_jobs"] == 1
    assert summary["completed_runs"] == 1
    assert summary["success_rate_pct"] == 100.0
    assert summary["workers"]["total"] == 1

    # Prometheus scrape endpoint returns expected metrics without leaking user emails/secrets.
    prom_resp = client.get("/metrics")
    assert prom_resp.status_code == 200
    body = prom_resp.text
    assert "jobflow_jobs_total 1.0" in body
    assert "jobflow_runs_success_rate_percent 100.0" in body
    assert "jobflow_queue_backlog" in body
    assert "jobflow_worker_count" in body
    assert "jobflow_http_requests_total" in body
    assert dev_user.email not in body

    # Optional bearer token protection on /metrics
    monkeypatch.setenv("METRICS_BEARER_TOKEN", "scrape-token-123")
    get_settings.cache_clear()
    try:
        assert client.get("/metrics").status_code == 401
        ok = client.get("/metrics", headers={"Authorization": "Bearer scrape-token-123"})
        assert ok.status_code == 200
    finally:
        get_settings.cache_clear()


def test_sse_events_and_live_log_streaming_auth_and_payloads(
    client: TestClient,
    db_engine: Engine,
    db_session: Session,
    dev_user,
    dev_headers: dict[str, str],
    make_user,
    auth_headers,
) -> None:
    # Unauthenticated SSE rejected
    assert client.get("/api/v1/stream/events?max_events=1").status_code == 401

    # Authenticated SSE metrics stream emits connected + metrics event
    with client.stream("GET", "/api/v1/stream/events?max_events=1", headers=dev_headers) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        raw = "".join(resp.iter_text())
    assert "event: connected" in raw
    assert "event: metrics" in raw
    assert '"total_jobs"' in raw

    # Live log streaming enforces RBAC and streams persisted ExecutionLog entries + done event
    sf = _sf(db_engine)
    job = Job(owner_id=dev_user.id, name="sse-log-job", job_type=JobType.NOOP)
    db_session.add(job)
    db_session.flush()
    run = JobRun(job_id=job.id, status=RunStatus.PENDING, attempt=1, priority=5)
    db_session.add(run)
    db_session.commit()
    execute_job_run(job_run_id=run.id, worker_name="sse-worker", session_factory=sf)

    other_dev = make_user("other-sse@jobflow.local", role=UserRole.DEVELOPER)
    denied = client.get(
        f"/api/v1/stream/job-runs/{run.id}/logs",
        headers=auth_headers(other_dev),
    )
    assert denied.status_code == 403

    with client.stream(
        "GET",
        f"/api/v1/stream/job-runs/{run.id}/logs",
        headers=dev_headers,
    ) as log_resp:
        assert log_resp.status_code == 200
        log_raw = "".join(log_resp.iter_text())

    assert "event: log" in log_raw
    assert "event: status" in log_raw
    assert "event: done" in log_raw
    assert uuid.UUID(str(run.id))
