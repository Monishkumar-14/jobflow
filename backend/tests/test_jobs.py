"""Tests for protected Job CRUD APIs, validation rules, error format, and DB constraints."""

import uuid

from fastapi.testclient import TestClient

from app.models import User


def _sample_job_payload(**overrides) -> dict:
    base = {
        "name": "daily-sales-report",
        "description": "Generates the daily sales summary CSV.",
        "job_type": "report_generation",
        "payload": {"report_id": "sales_daily", "format": "csv"},
        "priority": 7,
        "max_retries": 4,
        "retry_delay_seconds": 30,
        "timeout_seconds": 120,
    }
    base.update(overrides)
    return base


def test_create_and_get_job(
    client: TestClient,
    dev_user: User,
    dev_headers: dict[str, str],
) -> None:
    create_resp = client.post("/api/v1/jobs", json=_sample_job_payload(), headers=dev_headers)

    assert create_resp.status_code == 201
    created = create_resp.json()
    assert uuid.UUID(created["id"])
    assert created["owner_id"] == str(dev_user.id)
    assert created["name"] == "daily-sales-report"
    assert created["job_type"] == "report_generation"
    assert created["status"] == "active"
    assert created["priority"] == 7
    assert created["is_enabled"] is True
    assert created["created_at"].endswith("Z") or "+00:00" in created["created_at"]

    get_resp = client.get(f"/api/v1/jobs/{created['id']}", headers=dev_headers)
    assert get_resp.status_code == 200
    assert get_resp.json() == created


def test_create_job_defaults(client: TestClient, dev_headers: dict[str, str]) -> None:
    resp = client.post(
        "/api/v1/jobs",
        json={"name": "minimal-noop-job", "job_type": "noop"},
        headers=dev_headers,
    )

    assert resp.status_code == 201
    data = resp.json()
    assert data["payload"] == {}
    assert data["status"] == "active"
    assert data["priority"] == 5
    assert data["max_retries"] == 3
    assert data["retry_delay_seconds"] == 60
    assert data["timeout_seconds"] == 300
    assert data["is_enabled"] is True
    assert data["idempotency_key"] is None


def test_create_job_duplicate_name_returns_409(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    first = client.post("/api/v1/jobs", json=_sample_job_payload(), headers=dev_headers)
    assert first.status_code == 201

    duplicate = client.post("/api/v1/jobs", json=_sample_job_payload(), headers=dev_headers)
    assert duplicate.status_code == 409
    err = duplicate.json()["error"]
    assert err["code"] == "CONFLICT"
    assert "daily-sales-report" in err["message"]
    assert err["request_id"]


def test_create_job_duplicate_idempotency_key_returns_409(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    first = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(name="job-a", idempotency_key="idem-001"),
        headers=dev_headers,
    )
    assert first.status_code == 201

    second = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(name="job-b", idempotency_key="idem-001"),
        headers=dev_headers,
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "CONFLICT"


def test_create_job_rejects_unknown_job_type(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    resp = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(job_type="arbitrary_shell"),
        headers=dev_headers,
    )

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_create_job_rejects_forbidden_payload_keys(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    resp = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(
            payload={"nested": [{"Shell": "rm -rf /"}]},
        ),
        headers=dev_headers,
    )

    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert any("Shell" in detail["message"] for detail in err["details"])


def test_create_job_rejects_excessive_payload_depth(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    nested = {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}
    resp = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(payload=nested),
        headers=dev_headers,
    )

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_create_job_rejects_extra_fields_and_invalid_bounds(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    resp = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(priority=99, unexpected_field="nope"),
        headers=dev_headers,
    )

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_list_jobs_pagination_and_filters(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(name="alpha-sync", job_type="data_sync", priority=3),
        headers=dev_headers,
    )
    client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(
            name="beta-report",
            job_type="report_generation",
            priority=9,
            status="paused",
            is_enabled=False,
        ),
        headers=dev_headers,
    )
    client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(name="gamma-report", job_type="report_generation", priority=6),
        headers=dev_headers,
    )

    all_resp = client.get("/api/v1/jobs?limit=2&offset=0", headers=dev_headers)
    assert all_resp.status_code == 200
    body = all_resp.json()
    assert body["pagination"] == {"total": 3, "limit": 2, "offset": 0}
    assert [item["name"] for item in body["items"]] == ["beta-report", "gamma-report"]

    filtered = client.get(
        "/api/v1/jobs?job_type=report_generation&is_enabled=true",
        headers=dev_headers,
    )
    assert filtered.status_code == 200
    assert filtered.json()["pagination"]["total"] == 1
    assert filtered.json()["items"][0]["name"] == "gamma-report"

    searched = client.get("/api/v1/jobs?search=alpha", headers=dev_headers)
    assert searched.status_code == 200
    assert [item["name"] for item in searched.json()["items"]] == ["alpha-sync"]


def test_get_job_not_found_and_invalid_uuid(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    missing_id = uuid.uuid4()
    not_found = client.get(f"/api/v1/jobs/{missing_id}", headers=dev_headers)
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "NOT_FOUND"

    invalid = client.get("/api/v1/jobs/not-a-uuid", headers=dev_headers)
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"


def test_update_job_success_and_conflicts(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    job_a = client.post(
        "/api/v1/jobs",
        json=_sample_job_payload(name="job-a"),
        headers=dev_headers,
    ).json()
    client.post("/api/v1/jobs", json=_sample_job_payload(name="job-b"), headers=dev_headers)

    updated = client.put(
        f"/api/v1/jobs/{job_a['id']}",
        json={"priority": 10, "is_enabled": False, "description": None},
        headers=dev_headers,
    )
    assert updated.status_code == 200
    data = updated.json()
    assert data["priority"] == 10
    assert data["is_enabled"] is False
    assert data["description"] is None
    assert data["name"] == "job-a"

    conflict = client.put(
        f"/api/v1/jobs/{job_a['id']}",
        json={"name": "job-b"},
        headers=dev_headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "CONFLICT"

    null_required = client.put(
        f"/api/v1/jobs/{job_a['id']}",
        json={"name": None},
        headers=dev_headers,
    )
    assert null_required.status_code == 422
    assert null_required.json()["error"]["code"] == "VALIDATION_ERROR"

    empty_update = client.put(f"/api/v1/jobs/{job_a['id']}", json={}, headers=dev_headers)
    assert empty_update.status_code == 200
    assert empty_update.json()["priority"] == 10

    missing_update = client.put(
        f"/api/v1/jobs/{uuid.uuid4()}",
        json={"priority": 2},
        headers=dev_headers,
    )
    assert missing_update.status_code == 404


def test_delete_job_lifecycle(client: TestClient, dev_headers: dict[str, str]) -> None:
    created = client.post("/api/v1/jobs", json=_sample_job_payload(), headers=dev_headers).json()

    delete_resp = client.delete(f"/api/v1/jobs/{created['id']}", headers=dev_headers)
    assert delete_resp.status_code == 204
    assert delete_resp.content == b""

    get_after_delete = client.get(f"/api/v1/jobs/{created['id']}", headers=dev_headers)
    assert get_after_delete.status_code == 404

    delete_again = client.delete(f"/api/v1/jobs/{created['id']}", headers=dev_headers)
    assert delete_again.status_code == 404
