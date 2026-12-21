"""Tests for the health check endpoint and OpenAPI documentation availability."""

from fastapi.testclient import TestClient


def test_health_check_healthy(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["service"] == "JobFlow"
    assert body["version"] == "1.0.0"
    assert body["environment"] == "testing"
    assert body["database"]["status"] == "connected"
    assert isinstance(body["database"]["latency_ms"], (int, float))
    assert body["database"]["error"] is None
    assert "X-Request-ID" in response.headers
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def test_health_check_echoes_request_id(client: TestClient) -> None:
    custom_id = "test-req-12345"
    response = client.get("/health", headers={"X-Request-ID": custom_id})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == custom_id


def test_health_check_degraded_when_database_fails(
    client: TestClient,
    monkeypatch,
) -> None:
    def _broken_check(_db):
        return False, None, "Database connection failed."

    monkeypatch.setattr("app.api.v1.health.check_database_connection", _broken_check)

    response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"]["status"] == "disconnected"
    assert body["database"]["latency_ms"] is None
    assert body["database"]["error"] == "Database connection failed."


def test_openapi_schema_exposes_phase4_routes(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/health" in paths
    assert "/health/live" in paths
    assert "/health/ready" in paths
    assert "/metrics" in paths
    assert "/api/v1/metrics/summary" in paths
    assert "/api/v1/stream/events" in paths
    assert "/api/v1/stream/job-runs/{run_id}/logs" in paths
    assert "/api/v1/auth/register" in paths
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/auth/refresh" in paths
    assert "/api/v1/auth/logout" in paths
    assert "/api/v1/auth/me" in paths
    assert "/api/v1/jobs" in paths
    assert "/api/v1/jobs/{job_id}" in paths
    assert "/api/v1/jobs/{job_id}/trigger" in paths
    assert "/api/v1/schedules" in paths
    assert "/api/v1/schedules/{schedule_id}" in paths
    assert "/api/v1/schedules/{schedule_id}/enable" in paths
    assert "/api/v1/schedules/{schedule_id}/disable" in paths
    assert "/api/v1/schedules/{schedule_id}/pause" in paths
    assert "/api/v1/schedules/{schedule_id}/resume" in paths
    assert "/api/v1/job-runs" in paths
    assert "/api/v1/job-runs/{run_id}" in paths
    assert "/api/v1/job-runs/{run_id}/logs" in paths
    assert "/api/v1/job-runs/{run_id}/cancel" in paths
    assert "/api/v1/workers" in paths
    assert "/api/v1/workers/{worker_id}" in paths
    assert "/api/v1/workflows" in paths
    assert "/api/v1/workflows/{workflow_id}" in paths
    assert "/api/v1/workflows/{workflow_id}/run" in paths
    assert "/api/v1/workflows/{workflow_id}/runs" in paths
    assert "/api/v1/workflow-runs/{run_id}" in paths
    assert "/api/v1/job-runs/{run_id}/retry" in paths
    assert "/api/v1/dead-letter-jobs" in paths
    assert "/api/v1/dead-letter-jobs/{dlq_id}/retry" in paths
    assert "/api/v1/recovery-events" in paths
