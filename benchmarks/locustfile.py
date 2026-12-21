"""Locust load-testing suite for a live JobFlow API deployment.

Usage (requires a running JobFlow API, PostgreSQL, Redis, scheduler & workers):
    pip install locust
    set JOBFLOW_EMAIL=loadtest@jobflow.local
    set JOBFLOW_PASSWORD=StrongPassword!123
    locust -f benchmarks/locustfile.py --host http://localhost:8000 \
           --headless -u 20 -r 5 --run-time 60s --csv benchmarks/results/locust
"""

from __future__ import annotations

import os
import random
import uuid

from locust import HttpUser, between, task


class JobFlowApiUser(HttpUser):
    """Simulates authenticated developers submitting jobs and monitoring telemetry."""

    wait_time = between(0.2, 1.0)

    def on_start(self) -> None:
        email = os.getenv("JOBFLOW_EMAIL", f"load-{uuid.uuid4().hex[:8]}@example.com")
        password = os.getenv("JOBFLOW_PASSWORD", "LoadTestPass!123")

        # Attempt registration (idempotent if user already exists).
        self.client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "full_name": "Locust Load User",
                "password": password,
                "role": "developer",
            },
            name="/api/v1/auth/register",
        )
        resp = self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
            name="/api/v1/auth/login",
        )
        resp.raise_for_status()
        self.token = resp.json()["access_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.job_ids: list[str] = []

        # Seed one reusable job per virtual user.
        self._create_job()

    def _create_job(self) -> None:
        job_type = random.choice(["sample_report", "calculate_stats", "data_backup"])
        if job_type == "calculate_stats":
            job_payload: dict = {"values": [1.5, 2.5, 3.5, 4.5, 5.5]}
        elif job_type == "sample_report":
            job_payload = {"report_name": "load-test", "rows": 50, "format": "summary"}
        else:
            job_payload = {
                "source_dataset": "load_ds",
                "record_count": 200,
                "chunks": 2,
            }

        payload = {
            "name": f"locust-job-{uuid.uuid4().hex[:10]}",
            "job_type": job_type,
            "priority": random.choice([2, 5, 8, 10]),
            "payload": job_payload,
        }

        resp = self.client.post(
            "/api/v1/jobs",
            json=payload,
            headers=self.headers,
            name="/api/v1/jobs [create]",
        )
        if resp.status_code == 201:
            self.job_ids.append(resp.json()["id"])

    @task(5)
    def trigger_immediate_job(self) -> None:
        if not self.job_ids:
            self._create_job()
            return
        job_id = random.choice(self.job_ids)
        self.client.post(
            f"/api/v1/jobs/{job_id}/trigger",
            json={"idempotency_key": f"locust-{uuid.uuid4().hex}"},
            headers=self.headers,
            name="/api/v1/jobs/{id}/trigger",
        )

    @task(2)
    def poll_metrics_summary(self) -> None:
        self.client.get(
            "/api/v1/metrics/summary",
            headers=self.headers,
            name="/api/v1/metrics/summary",
        )

    @task(1)
    def list_workers(self) -> None:
        self.client.get(
            "/api/v1/workers",
            headers=self.headers,
            name="/api/v1/workers",
        )

    @task(1)
    def probe_readiness(self) -> None:
        self.client.get("/health/ready", name="/health/ready")
