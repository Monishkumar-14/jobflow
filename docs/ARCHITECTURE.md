# JobFlow Architecture & Production Engineering Guide

## 1. System Architecture

```mermaid
flowchart TB
    Browser["React 18 Dashboard (Nginx Unprivileged :8080)"]
    API["FastAPI Control Plane (Non-root :8000)"]
    Sched["Custom Scheduler Service (Polling + Outbox + Recovery)"]
    PG[("PostgreSQL 16 (Internal Network Only)")]
    Redis[("Redis 7 Broker (Internal Network Only)")]
    W1["Celery Worker 1"]
    W2["Celery Worker 2"]
    W3["Celery Worker 3"]
    Prom["Prometheus (Optional Profile)"]
    Graf["Grafana (Optional Profile)"]

    Browser -->|"REST + Bearer JWT"| API
    Browser -->|"SSE /api/v1/stream/*"| API
    API -->|"SQLAlchemy 2.0"| PG
    API -->|"Readiness / Metrics"| Prom
    Sched -->|"SKIP LOCKED / CAS + Outbox"| PG
    Sched -->|"Priority Queues"| Redis
    Redis --> W1
    Redis --> W2
    Redis --> W3
    W1 -->|"Leases + Logs + Heartbeats"| PG
    W2 -->|"Leases + Logs + Heartbeats"| PG
    W3 -->|"Leases + Logs + Heartbeats"| PG
    Prom -->|"Scrape /metrics"| API
    Graf -->|"PromQL"| Prom
```

---

## 2. Job Execution, Outbox & Recovery Flow

```mermaid
sequenceDiagram
    participant U as User / UI
    participant API as FastAPI API
    participant DB as PostgreSQL
    participant S as Scheduler & Recovery
    participant R as Redis / Celery
    participant W as Worker Pool

    U->>API: POST /api/v1/jobs/{id}/trigger
    API->>DB: Insert JobRun (PENDING) + OutboxEvent (PENDING)
    API-->>U: 201 Created (JobRun)
    S->>DB: Claim pending OutboxEvents
    S->>R: Publish task to priority queue
    S->>DB: Mark OutboxEvent PUBLISHED + JobRun QUEUED
    R->>W: Deliver task (at-least-once)
    W->>DB: Atomic CAS claim (status=RUNNING, lease_expires_at)
    W->>W: Execute allowlisted handler (timeout & cancel checks)
    alt Success
        W->>DB: Mark COMPLETED + ExecutionLog + sync DAG children
    else Retryable Error / Timeout
        W->>DB: Mark RETRYING + next_retry_at (exp backoff + jitter)
    else Permanent or Exhausted
        W->>DB: Mark FAILED + insert DeadLetterJob + block DAG children
    end
```

---

## 3. GitHub Actions CI/CD Pipeline

```mermaid
flowchart LR
    Lint["backend-lint (ruff check + format)"] --> Docker["docker-build (Multi-stage Buildx)"]
    Test["backend-tests (PG 16 + Redis 7 + Alembic + pytest)"] --> Docker
    FLint["frontend-lint (eslint + tsc --noEmit)"] --> FBuild["frontend-build (vite build)"]
    FTest["frontend-tests (vitest)"] --> FBuild
    FBuild --> Docker
    Sec["security-scan (pip-audit + npm audit + secret scan)"]
```

---

## 4. Phase 9 Code Review & Security Hardening Summary

| Severity | Finding | Resolution |
| --- | --- | --- |
| **High** | Unmatched 404 paths were emitted verbatim as Prometheus `path_template` labels (unbounded memory cardinality DoS). | Normalized unmatched routes to `"__unmatched__"` in `backend/app/main.py`. |
| **Medium** | `/metrics` bearer token check used non-constant-time `!=`. | Switched to `secrets.compare_digest` in `backend/app/api/v1/metrics.py`. |
| **Medium** | `frontend/Dockerfile` ran Nginx as `root` on port `80`. | Migrated to `nginxinc/nginx-unprivileged:1.27-alpine` (non-root UID `101`, port `8080`) with security headers. |
| **Medium** | `docker-compose.yml` did not pass Phase 8 env vars (`SSE_POLL_INTERVAL_SECONDS`, `METRICS_*`, `READINESS_CHECK_REDIS`) to `api`, and lacked `security_opt` and explicit healthchecks on `api`/`frontend`/`prometheus`/`grafana`. | Added env vars, explicit healthchecks on all 10 services, `no-new-privileges:true`, and healthy `depends_on` for Grafana. |
| **Medium** | `VIEWER` users with `JobAccess` grants could not view DLQ/recovery entries for granted jobs; DLQ retry lacked row lock. | Added `JobAccess` grant-aware filtering and `.with_for_update()` in `backend/app/api/v1/recovery.py`. |
| **Low** | `SlidingWindowRateLimiter._events` retained old IP keys indefinitely under churn. | Added stale-key pruning threshold (`max_keys=10_000`) in `backend/app/core/rate_limit.py`. |
| **Low** | `CORSMiddleware` allowed wildcard methods/headers; API responses lacked defensive browser headers. | Restricted CORS methods/headers and added `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`. |
| **Low** | `backend/Dockerfile` used a single-stage image. | Refactored into a two-stage build (`/opt/venv` builder → lean non-root `jobflow` runtime). |
| **Low** | `benchmarks/locustfile.py` used `.local` TLD rejected by `email-validator`. | Switched default email domain to `@example.com`. |
| **Note** | `compute_metrics_summary` loads `JobRun` rows into Python memory for aggregation. | Acceptable for portfolio/medium scale; tracked for SQL `GROUP BY` optimization at high run volume. |

### At-Least-Once Semantics & Exactly-Once Caveat

Celery + Redis provide **at-least-once** delivery. JobFlow minimizes duplicate side effects through idempotency keys, transactional outbox dispatch, and atomic database CAS lease claims (`PENDING`/`QUEUED` → `RUNNING`). External side effects inside future non-idempotent handlers still require idempotent downstream APIs.
