# JobFlow — Distributed Job Scheduling System

> A production-inspired, open-source distributed job scheduling and DAG workflow orchestration platform inspired by **Apache Airflow**, **Celery**, and enterprise schedulers — engineered for zero-cost local development and free-tier showcase deployment.

![Status](https://img.shields.io/badge/version-1.0.0-blue)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![License](https://img.shields.io/badge/license-MIT-green)

---

## 1. Problem Statement

Modern backend systems need reliable background execution for ETL pipelines, report generation, analytics, and scheduled maintenance. Simple `cron` scripts break down quickly: they lack retry backoff, crash recovery, priority routing, dependency graphs, RBAC, audit trails, and real-time visibility. **JobFlow** solves these challenges with a clean, modular control plane and horizontally scalable worker pool.

## 2. Key Features

- **Allowlisted Job Management:** Create, edit, filter, paginate, trigger, and delete safe Pydantic-validated jobs (no arbitrary shell execution).
- **Custom Scheduling Engine:** Immediate, one-time, and recurring cron schedules with IANA timezone → UTC conversion, priority levels (`critical`/`high`/`medium`/`low`), lifecycle controls (`enable`/`disable`/`pause`/`resume`), and misfire policies (`skip`/`run_once`/`catch_up`).
- **Distributed Worker Pool:** Redis + Celery execution across multiple workers with transactional outbox dispatch, heartbeats, priority queues, and `--prefetch-multiplier=1`.
- **DAG Workflow Engine:** Create multi-step dependency graphs validated via Kahn's algorithm, execute independent nodes in parallel, propagate failures transitively (`BLOCKED`), and visualize graphs with React Flow.
- **Fault Tolerance & Recovery:** Exponential backoff with jitter, retryable vs permanent error classification, execution leases, worker-crash recovery, dead-letter queue (DLQ), manual retries, and cooperative cancellation.
- **Security & RBAC:** Argon2id password hashing, rotating JWT access/refresh tokens (SHA-256 hashed), `admin`/`developer`/`viewer` RBAC with `JobAccess` grants, rate limiting, and audit logs.
- **Observability & Dashboard:** 11-page React 18 / TypeScript dashboard, authenticated SSE live metrics & log tailing, Prometheus `/metrics`, Grafana dashboard (11 panels), structured JSON logging with secret redaction, and correlation IDs.
- **Read-Only Public Demo Mode:** Optional `VITE_DEMO_MODE=true` build for zero-cost static hosting (Cloudflare Pages / Vercel) with clearly labelled simulated data.

## 3. Technology Stack

| Layer | Technologies |
| --- | --- |
| **Backend** | Python 3.12, FastAPI, SQLAlchemy 2.0, PostgreSQL 16, Alembic, Pydantic Settings, `croniter`, `zoneinfo` |
| **Distributed Processing** | Redis 7, Celery 5, Transactional Outbox, Custom Python Scheduler |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, Recharts, React Flow (`@xyflow/react`) |
| **Auth & Security** | Argon2id (`argon2-cffi`), PyJWT (rotating refresh), RBAC + `JobAccess`, JSON log secret redaction |
| **Observability** | Server-Sent Events (SSE), Prometheus (`prometheus-client`), Grafana |
| **Testing & DevOps** | Pytest, Vitest, ESLint, Ruff, Locust, Docker (multi-stage non-root), Docker Compose, GitHub Actions CI |

---

## 4. System Architecture Diagram

```mermaid
flowchart TB
    Browser["React 18 Dashboard (Nginx Unprivileged :8080)"]
    API["FastAPI Control Plane (Non-root UID 10001 :8000)"]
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
    Sched -->|"FOR UPDATE SKIP LOCKED + Outbox"| PG
    Sched -->|"Priority Queues"| Redis
    Redis --> W1 & W2 & W3
    W1 & W2 & W3 -->|"CAS Leases + Logs + Heartbeats"| PG
    Prom -->|"Scrape /metrics"| API
    Graf -->|"PromQL"| Prom
```

## 5. Database ER Diagram

```mermaid
erDiagram
    USERS ||--o{ REFRESH_TOKENS : owns
    USERS ||--o{ AUDIT_LOGS : performs
    USERS ||--o{ JOBS : owns
    USERS ||--o{ JOB_ACCESS : granted
    USERS ||--o{ WORKFLOWS : owns
    JOBS ||--o{ JOB_ACCESS : shares
    JOBS ||--o{ SCHEDULES : triggers
    JOBS ||--o{ JOB_RUNS : executes
    SCHEDULES ||--o{ JOB_RUNS : spawns
    WORKERS ||--o{ JOB_RUNS : runs
    JOB_RUNS ||--o{ EXECUTION_LOGS : emits
    JOB_RUNS ||--o| OUTBOX_EVENTS : publishes
    JOB_RUNS ||--o| DEAD_LETTER_JOBS : escalates
    JOB_RUNS ||--o{ RECOVERY_EVENTS : records
    WORKFLOWS ||--o{ WORKFLOW_NODES : contains
    WORKFLOWS ||--o{ WORKFLOW_DEPENDENCIES : connects
    WORKFLOWS ||--o{ WORKFLOW_RUNS : executes
    WORKFLOW_RUNS ||--o{ WORKFLOW_NODE_RUNS : tracks
    WORKFLOW_NODES ||--o{ WORKFLOW_NODE_RUNS : instantiates
    JOB_RUNS ||--o| WORKFLOW_NODE_RUNS : backs
```

## 6. Job Execution Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> QUEUED: Outbox published to Redis
    QUEUED --> RUNNING: Atomic CAS lease claim
    PENDING --> RUNNING: Direct execution claim
    RUNNING --> COMPLETED: Handler succeeds
    RUNNING --> RETRYING: Retryable error / timeout (attempt <= max_retries)
    RETRYING --> PENDING: Backoff + jitter elapsed
    RUNNING --> FAILED: Permanent error or retries exhausted -> DLQ
    RUNNING --> TIMED_OUT: Deadline exceeded -> DLQ
    PENDING --> CANCELLED: User cancelled
    RUNNING --> CANCELLED: Cooperative cancel signal
    COMPLETED --> [*]
    FAILED --> PENDING: Manual retry API
```

## 7. Scheduler Algorithm

1. Poll `schedules` where `is_active = true`, `status = 'active'`, and `next_run_at <= now_utc`, ordered by `priority DESC, next_run_at ASC`.
2. Acquire rows safely across concurrent scheduler replicas using PostgreSQL **`FOR UPDATE SKIP LOCKED`**.
3. Resolve missed occurrences according to `misfire_policy` (`skip`, `run_once`, or bounded `catch_up`).
4. Compute deterministic `occurrence_id = "{schedule_id}:{iso_utc}"` (unique DB constraint prevents duplicates after restarts).
5. Insert `JobRun(PENDING)` and `OutboxEvent(PENDING)` in the same transaction; persist updated `last_run_at` and next UTC `next_run_at`.

## 8. Worker Coordination & Outbox Pattern

- **Dual-write safety:** `OutboxEvent` rows are committed atomically with `JobRun` rows in PostgreSQL before any Celery publish call.
- **Priority routing:** Jobs route to `critical`, `high`, `medium`, or `low` queues consumed in strict order with `--prefetch-multiplier=1`.
- **Heartbeats & exclusive leases:** Workers update `last_heartbeat_at` every `10s` and claim jobs via atomic conditional `UPDATE` setting `lease_owner_worker_id` and `lease_expires_at`.

## 9. DAG Execution Mechanism

- **Validation (`backend/app/workflows/dag.py`):** Uses **Kahn's algorithm** ($O(V + E)$) to reject empty graphs, blank/duplicate keys, unknown node references, duplicate edges, self-loops, and cycles.
- **Parallel waves:** Computes `execution_levels` and React Flow `(x, y)` coordinates; root nodes launch concurrently.
- **Fan-in & failure propagation:** `sync_node_run_from_job_run()` dispatches a child only when all parents complete; any parent failure transitively marks descendants `BLOCKED`.

## 10. Retry & Failure Recovery

- Backoff formula: `min(base * multiplier^(attempt - 1), max_delay) + jitter` (default `5s → 10s → 20s` with up to 20% jitter).
- `RecoveryService` marks stale workers `OFFLINE`, atomically CAS-recovers orphaned `RUNNING` runs (or dead-letters exhausted ones), and dispatches due `RETRYING` runs.
- *Delivery semantics:* **At-least-once** via Redis/Celery with effectively-once DB state transitions via idempotency keys and CAS leases.

## 11. Security Architecture

- No arbitrary shell commands, `eval`, or host filesystem access — strict `JobType` enum + Pydantic parameter validation.
- Argon2id password hashing + dummy-hash timing parity + rotating SHA-256 hashed refresh tokens + admin self-registration blocked (`403`).
- Recursive secret redaction in JSON logs (`[REDACTED]`), constant-time `secrets.compare_digest` check on `METRICS_BEARER_TOKEN`, Prometheus 404 label normalization (`__unmatched__`), restrictive CORS, and defensive HTTP headers.
- Non-root containers (backend UID `10001`, unprivileged Nginx UID `101`), `no-new-privileges:true`, and PostgreSQL/Redis unexposed on host ports.

---

## 12. API Documentation

Interactive OpenAPI/Swagger UI is served at `http://localhost:8000/docs` (ReDoc at `/redoc`):

- **Health & Monitoring:** `GET /health`, `/health/live`, `/health/ready`, `/metrics`, `/api/v1/metrics/summary`
- **Live SSE Streams:** `GET /api/v1/stream/events`, `/api/v1/stream/job-runs/{run_id}/logs`
- **Auth:** `POST /api/v1/auth/{register,login,refresh,logout}`, `GET /api/v1/auth/me`
- **Jobs & Runs:** `POST/GET /api/v1/jobs`, `GET/PUT/DELETE /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/trigger`, `GET /api/v1/job-runs`, `GET /api/v1/job-runs/{id}/logs`, `POST /api/v1/job-runs/{id}/{cancel,retry}`
- **Schedules:** `POST/GET /api/v1/schedules`, `DELETE /api/v1/schedules/{id}`, `POST /api/v1/schedules/{id}/{enable,disable,pause,resume}`
- **Workflows:** `POST/GET /api/v1/workflows`, `GET/DELETE /api/v1/workflows/{id}`, `POST /api/v1/workflows/{id}/run`, `GET /api/v1/workflow-runs/{run_id}`
- **Workers & Recovery:** `GET /api/v1/workers`, `GET /api/v1/dead-letter-jobs`, `POST /api/v1/dead-letter-jobs/{id}/retry`, `GET /api/v1/recovery-events`

---

## 13. Local Installation & Docker Commands

### Full Distributed Stack (Docker Compose)

```powershell
Copy-Item .env.example .env
# Edit .env with strong random POSTGRES_PASSWORD and JWT_SECRET_KEY
docker compose up --build -d
docker compose ps

# Optional Prometheus + Grafana observability stack
docker compose --profile monitoring up --build -d
```

- Frontend Dashboard: `http://localhost:3000` (container port `8080`)
- FastAPI & Swagger: `http://localhost:8000/docs`
- Prometheus: `http://localhost:9090` · Grafana: `http://localhost:3001`

### Local Development (No Docker Required — SQLite Mode)

```powershell
# Backend
Set-Location backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000

# Frontend (new terminal)
Set-Location frontend
npm ci
npm run dev
```

---

## 14. Environment Variables

See [.env.example](.env.example) (local Docker) and [.env.production.example](.env.production.example) (free-tier cloud). Key variables:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL (`postgresql+psycopg://...`) or SQLite URL |
| `REDIS_URL` | Redis broker URL (`redis://` or Upstash `rediss://`) |
| `JWT_SECRET_KEY` | Strong 32+ char signing secret (strictly enforced in `staging`/`production`) |
| `CORS_ORIGINS` | Allowed frontend HTTPS origins (JSON array) |
| `METRICS_BEARER_TOKEN` | Optional bearer token guarding `/metrics` |
| `WORKER_CONCURRENCY` | Celery tasks per worker instance (default `2`) |
| `VITE_API_URL` / `VITE_DEMO_MODE` | Frontend API origin or explicit read-only demo mode |

---

## 15. Testing & CI/CD Pipeline

```powershell
# Backend
backend\.venv\Scripts\ruff.exe format --check backend\app backend\tests backend\alembic
backend\.venv\Scripts\ruff.exe check backend\app backend\tests backend\alembic benchmarks\locustfile.py benchmarks\run_local_benchmark.py
backend\.venv\Scripts\pytest.exe backend\tests

# Frontend
Set-Location frontend
npm run lint; npm run typecheck; npm run test; npm run build
```

[GitHub Actions CI](.github/workflows/ci.yml) runs 7 stages: `backend-lint` (Ruff check + format), `backend-tests` (PostgreSQL 16 + Redis 7 service containers + Alembic `upgrade → downgrade → upgrade` + pytest), `frontend-lint` (ESLint + `tsc --noEmit`), `frontend-tests` (Vitest), `frontend-build` (Vite), `docker-build` (multi-stage Buildx), and `security-scan` (`pip-audit`, `npm audit`, secret scan).

---

## 16. Benchmark Results (Actually Measured — Local SQLite)

Measured via `benchmarks/run_local_benchmark.py` (Windows 11, 8 cores, SQLite WAL + in-process `queue.Queue` — **not** networked Docker/PostgreSQL/Redis). See [docs/BENCHMARKS.md](docs/BENCHMARKS.md) for full caveats and Locust commands.

| Jobs | Workers | Wall (s) | Throughput (jobs/s) | Exec Latency avg / p95 (ms) | Utilization |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 1 / 2 / 3 | 9.83 / 7.90 / 5.38 | 10.17 / 12.66 / 18.58 | 58.92 / 124.22 / 119.63 (avg) | ~99.6% |
| 500 | 1 / 2 / 3 | 52.43 / 35.96 / 29.67 | 9.54 / 13.90 / 16.85 | 82.73 / 113.98 / 138.43 (avg) | ~99.9% |
| 1000 | 1 / 2 / 3 | 53.31 / 41.50 / 34.29 | 18.76 / 24.10 / 29.17 | 43.82 / 68.75 / 84.62 (avg) | ~99.9% |

- **Worker-crash recovery:** **`99.06 ms`** detection + lease recovery + healthy-worker re-execution (excludes live heartbeat timeout & poll interval).

---

## 17. Screenshots & Live Demo

- **Live Demo URL:** *Not yet deployed* (ready for zero-cost read-only Cloudflare Pages deploy with `VITE_DEMO_MODE=true`; see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).
- **Screenshots:** *Add captured PNGs from your local run under `docs/screenshots/` before sharing publicly.*

## 18. Known Limitations

- Docker, PostgreSQL, Redis, Prometheus, and Grafana are **not installed** on the development laptop, so live multi-container verification remains unexecuted locally (validated structurally and wired in CI).
- Free-tier web hosting (Render Free) sleeps after 15 minutes and excludes background workers; full distributed execution runs via Docker Compose or an always-on VM.
- In-memory rate limiter is single-instance; `compute_metrics_summary` loads `JobRun` rows into Python memory.

## 19. Future Improvements

- Execute live Docker Compose & Locust distributed benchmarks against PostgreSQL 16 + Redis 7.
- Move rate limiting to Redis and push metrics summary aggregation into SQL `GROUP BY` queries.
- Add OpenTelemetry distributed tracing across API → outbox → Celery worker spans.
- Add role-based webhook/email alerting channels and workflow versioning.

## 20. Documentation & Portfolio Links

- [Architecture & Security Audit](docs/ARCHITECTURE.md)
- [Benchmarks & Load Testing](docs/BENCHMARKS.md)
- [Free-Tier Deployment Strategy](docs/DEPLOYMENT.md)
- [Interview Prep Guide (30 Q&As)](docs/INTERVIEW_GUIDE.md)
- [Resume, LinkedIn & Demo Script](docs/PORTFOLIO.md)
- [Project Context & Phase Status](PROJECT_CONTEXT.md)

## 21. License

Released under the [MIT License](LICENSE).
#   j o b f l o w  
 