"""Integration tests verifying RBAC, job ownership, viewer grants, and audit logging."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, JobAccess, UserRole


def test_unauthenticated_job_endpoints_return_401(client: TestClient) -> None:
    assert client.get("/api/v1/jobs").status_code == 401
    assert client.post("/api/v1/jobs", json={"name": "x", "job_type": "noop"}).status_code == 401
    assert client.get("/api/v1/jobs/00000000-0000-0000-0000-000000000000").status_code == 401
    assert (
        client.put(
            "/api/v1/jobs/00000000-0000-0000-0000-000000000000",
            json={"priority": 2},
        ).status_code
        == 401
    )
    assert client.delete("/api/v1/jobs/00000000-0000-0000-0000-000000000000").status_code == 401


def test_rbac_ownership_and_viewer_access_matrix(
    client: TestClient,
    db_session: Session,
    make_user,
    auth_headers,
) -> None:
    admin = make_user("admin@jobflow.local", role=UserRole.ADMIN)
    dev_a = make_user("deva@jobflow.local", role=UserRole.DEVELOPER)
    dev_b = make_user("devb@jobflow.local", role=UserRole.DEVELOPER)
    viewer = make_user("viewer@jobflow.local", role=UserRole.VIEWER)

    admin_h = auth_headers(admin)
    dev_a_h = auth_headers(dev_a)
    dev_b_h = auth_headers(dev_b)
    viewer_h = auth_headers(viewer)

    # Developers can create jobs with the same name scoped to their own owner_id.
    job_a = client.post(
        "/api/v1/jobs",
        json={"name": "daily-report", "job_type": "report_generation"},
        headers=dev_a_h,
    )
    assert job_a.status_code == 201
    job_a_id = job_a.json()["id"]

    job_b = client.post(
        "/api/v1/jobs",
        json={"name": "daily-report", "job_type": "report_generation"},
        headers=dev_b_h,
    )
    assert job_b.status_code == 201
    job_b_id = job_b.json()["id"]

    # Developer sees only own jobs; cannot read/update/delete another developer's job.
    dev_a_list = client.get("/api/v1/jobs", headers=dev_a_h).json()
    assert dev_a_list["pagination"]["total"] == 1
    assert dev_a_list["items"][0]["id"] == job_a_id

    assert client.get(f"/api/v1/jobs/{job_b_id}", headers=dev_a_h).status_code == 403
    assert (
        client.put(
            f"/api/v1/jobs/{job_b_id}",
            json={"priority": 9},
            headers=dev_a_h,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/jobs/{job_b_id}", headers=dev_a_h).status_code == 403

    # Viewer cannot create, update, or delete jobs.
    assert (
        client.post(
            "/api/v1/jobs",
            json={"name": "nope", "job_type": "noop"},
            headers=viewer_h,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/jobs/{job_a_id}",
            json={"priority": 1},
            headers=viewer_h,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/jobs/{job_a_id}", headers=viewer_h).status_code == 403

    # Viewer initially sees zero jobs and gets 403 on unauthorized job.
    assert client.get("/api/v1/jobs", headers=viewer_h).json()["pagination"]["total"] == 0
    assert client.get(f"/api/v1/jobs/{job_a_id}", headers=viewer_h).status_code == 403

    # Grant explicit read access to Viewer for job_a.
    import uuid

    grant = JobAccess(
        job_id=uuid.UUID(job_a_id),
        user_id=viewer.id,
        granted_by_id=admin.id,
    )
    db_session.add(grant)
    db_session.commit()

    viewer_list = client.get("/api/v1/jobs", headers=viewer_h).json()
    assert viewer_list["pagination"]["total"] == 1
    assert viewer_list["items"][0]["id"] == job_a_id
    assert client.get(f"/api/v1/jobs/{job_a_id}", headers=viewer_h).status_code == 200
    assert client.get(f"/api/v1/jobs/{job_b_id}", headers=viewer_h).status_code == 403

    # Admin has full access to all jobs.
    admin_list = client.get("/api/v1/jobs", headers=admin_h).json()
    assert admin_list["pagination"]["total"] == 2
    assert (
        client.put(
            f"/api/v1/jobs/{job_b_id}",
            json={"priority": 10},
            headers=admin_h,
        ).status_code
        == 200
    )
    assert client.delete(f"/api/v1/jobs/{job_b_id}", headers=admin_h).status_code == 204

    # Audit logs recorded job creations, updates, denials, and deletions.
    actions = [entry.action for entry in db_session.scalars(select(AuditLog)).all()]
    assert "job.created" in actions
    assert "job.updated" in actions
    assert "job.deleted" in actions
    assert "job.access.denied" in actions
