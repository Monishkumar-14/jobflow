# JobFlow Technical Interview Preparation Guide

Every answer below is grounded directly in the actual JobFlow codebase (`backend/`, `frontend/`, `monitoring/`, `.github/workflows/ci.yml`).

---

## 30-Second Project Introduction

> "I built **JobFlow**, an open-source distributed job scheduling and DAG workflow orchestration platform inspired by Apache Airflow and Celery. It combines a FastAPI control plane, PostgreSQL 16 with SQLAlchemy 2.0 and Alembic migrations, a custom Python cron scheduler using row-level locking, Redis and Celery workers connected via a transactional outbox, a DAG engine with Kahn's topological sorting, fault tolerance with exponential backoff, execution leases, and dead-letter queues, a React/TypeScript dashboard with React Flow, live SSE log streaming, Prometheus/Grafana observability, and a 7-stage GitHub Actions CI pipeline."

---

## 2-Minute Architecture Walkthrough

1. **Control Plane (`backend/app/main.py`, `api/v1/`):** FastAPI REST API secured with Argon2id password hashing, rotating JWT access/refresh tokens with SHA-256 hashed persistence, RBAC (`admin`, `developer`, `viewer` with `JobAccess` grants), and audit logging. Arbitrary shell execution is forbidden — only Pydantic-validated allowlisted job handlers exist.
2. **Custom Scheduling Engine (`backend/app/scheduler/`):** Instead of blindly using Celery Beat, I wrote a standalone Python scheduler supporting immediate, one-time, and cron schedules with `zoneinfo` timezone conversion to UTC, priority ordering (`Critical` → `Low`), misfire policies (`skip`, `run_once`, `catch_up`), unique `occurrence_id` constraints, and PostgreSQL `FOR UPDATE SKIP LOCKED` claims so multiple scheduler replicas never double-trigger a schedule.
3. **Distributed Worker System (`backend/app/workers/`):** A transactional `outbox_events` table bridges PostgreSQL and Redis/Celery so DB commits and broker publishes never drift out of sync. Multiple workers consume priority queues (`critical`, `high`, `medium`, `low`), emit periodic heartbeats, claim runs atomically via DB compare-and-swap (CAS), and persist structured `ExecutionLog` rows.
4. **DAG Workflow Engine (`backend/app/workflows/`):** Validates graphs with Kahn's algorithm to reject empty workflows, self-loops, duplicate edges, and cycles, computes deterministic parallel execution levels and React Flow `(x, y)` coordinates, dispatches independent nodes concurrently, and transitively marks downstream dependents as `BLOCKED` on parent failure.
5. **Fault Tolerance (`backend/app/recovery/`):** Distinguishes retryable vs permanent failures, applies capped exponential backoff with jitter (`5s → 10s → 20s` baseline), tracks execution leases and worker heartbeat timeouts, recovers orphaned runs atomically, and routes exhausted/permanent failures to a `dead_letter_jobs` queue with manual retry APIs.
6. **Dashboard & Observability (`frontend/`, `monitoring/`):** React 18 + TypeScript + Vite + Tailwind dashboard with 11 pages, authenticated `fetch`-based SSE streams (Bearer header, never token in URL), Prometheus `/metrics` with low-cardinality labels (`__unmatched__` for 404s), auto-provisioned Grafana dashboard (11 panels), and structured JSON logs with recursive secret redaction.

---

## Core Deep-Dive Cheat Sheet

- **Database Design:** `users`, `refresh_tokens`, `audit_logs`, `jobs`, `job_access`, `schedules`, `job_runs`, `execution_logs`, `workers`, `outbox_events`, `workflows`, `workflow_nodes`, `workflow_dependencies`, `workflow_runs`, `workflow_node_runs`, `dead_letter_jobs`, `recovery_events`. All timestamps stored in UTC; Alembic migrations `0001` through `0006` verified `upgrade → downgrade → upgrade`.
- **Priority Queue Implementation:** Semantic priorities (`critical=10`, `high=8`, `medium=5`, `low=2`) route via `queue_for_priority()` into 4 Celery queues consumed in order `-Q critical,high,medium,low` with `--prefetch-multiplier=1` so slow low-priority tasks do not starve urgent jobs.
- **Race Condition Prevention:** Scheduler uses `FOR UPDATE SKIP LOCKED` + unique `occurrence_id`; workers use atomic `UPDATE job_runs SET status='running', lease_owner_worker_id=... WHERE id=... AND status IN ('pending','queued')`; recovery uses atomic CAS `WHERE status='running'`; DLQ retry uses `.with_for_update()`.
- **At-Least-Once vs Exactly-Once:** Celery + Redis deliver **at-least-once**. JobFlow prevents duplicate DB state transitions with idempotency keys, outbox tracking, and CAS leases, while documenting clearly that external side effects still require idempotent downstream receivers.
- **Benchmarks (Honest Numbers):** On local Windows 11 (8 cores, SQLite WAL + in-process queue, NOT Docker/PG/Redis): 1000 jobs scaled from **18.76 jobs/s** (1 worker, 53.3s) → **24.10 jobs/s** (2 workers, 41.5s) → **29.17 jobs/s** (3 workers, 34.3s), and crash recovery completed in **99.06 ms**. Per-job latency rose from 43.82 ms → 84.62 ms due to SQLite single-writer lock contention — a great talking point explaining *why* PostgreSQL is used in production!

---

## 30 Technical Interview Questions & Project-Specific Answers

1. **Why build a custom scheduler instead of using Celery Beat?**
   Celery Beat stores state on a single schedule file/instance, lacks native multi-replica HA locking, and does not natively model misfire policies, priority ordering, or transactional outbox integration. JobFlow's scheduler stores schedules in PostgreSQL, uses `FOR UPDATE SKIP LOCKED`, enforces unique `occurrence_id`s, and supports `skip`, `run_once`, and `catch_up` misfire handling.

2. **How do you prevent two scheduler replicas from scheduling the same cron occurrence?**
   Two layers: pessimistic row locking (`FOR UPDATE SKIP LOCKED`) when querying due schedules in PostgreSQL, plus a unique database constraint on `occurrence_id` (`{schedule_id}:{iso_timestamp_utc}`) so even a race or restart cannot insert duplicate `JobRun` rows.

3. **How do you solve the dual-write problem between PostgreSQL and Redis?**
   With the **Transactional Outbox Pattern** (`outbox_events` table). Creating a `JobRun` and its `OutboxEvent` happen in the exact same ACID database transaction. The scheduler later reads `PENDING` outbox rows, publishes to Celery/Redis, and marks them `PUBLISHED`. If Redis goes down, events stay safely persisted in PostgreSQL and retry automatically when Redis recovers.

4. **How do you prevent duplicate job execution when Redis delivers a task twice?**
   In `app/workers/executor.py`, every worker runs an atomic conditional `UPDATE` transitioning `status` from `PENDING`/`QUEUED` to `RUNNING` and setting `lease_owner_worker_id` and `lease_expires_at`. Only one worker gets `rowcount == 1`; duplicate deliveries see `rowcount == 0` and safely exit as no-ops.

5. **Does JobFlow guarantee exactly-once execution?**
   No — Celery + Redis provide **at-least-once** delivery. JobFlow achieves *effectively-once state transitions inside PostgreSQL* via idempotency keys, outbox state, and CAS leases, but a worker crashing *after* calling an external API and *before* committing to PostgreSQL could re-run that external call. Downstream handlers must be idempotent.

6. **How does your DAG cycle detection work, and what is its time complexity?**
   `app/workflows/dag.py` implements **Kahn's algorithm** (in-degree tracking + BFS queue). It runs in $O(V + E)$ time and space. If `len(topo_order) < len(node_keys)`, remaining nodes with `in_degree > 0` belong to or depend on a cycle and are rejected with a descriptive `InvalidDAGError`.

7. **How does Kahn's algorithm help execute independent workflow nodes in parallel?**
   JobFlow executes Kahn's algorithm wave-by-wave to produce `execution_levels: list[list[str]]`. Nodes in the same level have all dependencies satisfied and are dispatched concurrently. When a worker finishes a node run, `sync_node_run_from_job_run()` checks every child node and dispatches it as soon as all parent nodes succeed.

8. **What happens when a parent node fails in a DAG workflow?**
   Failure propagates transitively: dependent downstream nodes are marked `BLOCKED` rather than left stuck in `PENDING`, and the overall `WorkflowRun` transitions cleanly to `FAILED`.

9. **How do you handle worker crashes mid-execution?**
   Workers update `last_heartbeat_at` periodically and claim `JobRun` rows with `lease_expires_at`. `RecoveryService.run_cycle()` marks workers offline after `worker_heartbeat_timeout_seconds` (default 30s), scans `RUNNING` jobs owned by offline workers or with expired leases, atomically CAS-resets eligible runs (`attempt <= max_retries`) back to `PENDING` with outbox re-dispatch, or moves exhausted runs to `dead_letter_jobs`.

10. **How do you distinguish retryable vs permanent failures?**
    Handlers raise typed exceptions (`RetryableJobError`, `TaskExecutionTimeoutError`, `PermanentJobError`). Parameter `ValidationError` and `PermanentJobError` bypass retries and go straight to the Dead-Letter Queue (`dead_letter_jobs`), whereas transient errors and timeouts retry with exponential backoff up to `max_retries`.

11. **Explain your exponential backoff formula and why jitter matters.**
    `compute_backoff_seconds()` in `app/recovery/backoff.py` computes `min(base * multiplier^(attempt - 1), max_delay)` plus additive random jitter `[0, capped * jitter_ratio]`. With default `base=5s, multiplier=2`, retries wait ~`5s → 10s → 20s`. Jitter prevents the **thundering herd** problem when many jobs fail simultaneously during an outage.

12. **Why did you use Argon2id instead of bcrypt or SHA-256?**
    SHA-256 is too fast and vulnerable to GPU brute forcing. Argon2id (via `argon2-cffi`) is memory-hard (64 MiB default), resisting both GPU cracking and side-channel attacks. I also run a dummy Argon2 verification on unknown emails (`verify_dummy_password`) to maintain timing parity and prevent user enumeration.

13. **How are JWT refresh tokens secured and revoked?**
    Refresh tokens are signed JWTs, rotated on every `/auth/refresh` call, and **only their SHA-256 hashes** are stored in `refresh_tokens`. Logout revokes either a single token or all active sessions for the user.

14. **How do you prevent privilege escalation during registration?**
    `/api/v1/auth/register` explicitly rejects `role="admin"` with HTTP `403`, allowing self-registration only as `developer` or `viewer`. RBAC checks run via FastAPI dependencies (`require_roles`) plus resource ownership / `JobAccess` grant queries.

15. **Why did you disable arbitrary shell command execution?**
    Executing user-provided shell commands creates trivial Remote Code Execution (RCE). JobFlow enforces an allowlisted `JobType` enum mapped to predefined, Pydantic-validated handlers (`sample_report`, `sample_csv`, `calculate_stats`, `data_backup`, `long_running_computation`, etc.) in `app/workers/handlers.py`.

16. **Why did you choose Server-Sent Events (SSE) over WebSockets?**
    Live dashboard metrics and log tailing are strictly unidirectional (server → client). SSE runs over plain HTTP/1.1, works cleanly through Nginx with `proxy_buffering off`, supports sending `Authorization: Bearer` headers via `fetch` streaming (avoiding JWT leakage in URL query parameters), and reconnects cleanly with exponential backoff in `useSSEStream.ts`.

17. **What high-cardinality bug did you catch in your Prometheus middleware?**
    Initially, unmatched 404 routes fell back to `request.url.path` as the `path_template` label, allowing random 404 scans to blow up Prometheus memory. In Phase 9 I fixed `main.py` to normalize unmatched routes to `"__unmatched__"`.

18. **How do you prevent secrets from leaking into logs or `/metrics`?**
    `JsonLogFormatter` recursively calls `redact_sensitive()` to mask keys matching `password`, `secret`, `token`, `authorization`, `api_key`, `cookie`, `credential`, and `dsn` to `"[REDACTED]"`. Prometheus metrics expose only aggregate counters/gauges with low-cardinality labels — never emails, IDs, or payloads — and `/metrics` supports an optional constant-time `METRICS_BEARER_TOKEN` check via `secrets.compare_digest`.

19. **Why did `exec_latency_avg_ms` increase with more workers in your local benchmark?**
    Because local benchmarks used SQLite (`WAL` mode). Even with WAL, SQLite allows only **one concurrent writer**, so 2 and 3 worker threads contended on the database write lock for status updates and log inserts. Still, wall-clock throughput scaled from `18.76` → `29.17 jobs/s` (`1.55×`) on 1000 jobs because sleep/compute steps ran in parallel. PostgreSQL eliminates this global writer lock via row-level locking.

20. **How did you harden your Docker containers?**
    Both `backend/Dockerfile` and `frontend/Dockerfile` use **multi-stage builds**. The backend runs as UID `10001` (`jobflow`) with only `/opt/venv` copied from the builder; the frontend uses `nginxinc/nginx-unprivileged:1.27-alpine` (UID `101`, port `8080`). All Compose services enforce `security_opt: ["no-new-privileges:true"]`, explicit healthchecks, and keep PostgreSQL and Redis off host ports.

21. **Why use `--prefetch-multiplier=1` on Celery workers?**
    By default Celery prefetches `4 × concurrency` tasks per worker. With priority queues and variable task durations, prefetching causes head-of-line blocking where a slow task traps high-priority tasks behind it. Setting `--prefetch-multiplier=1` ensures workers pull one task at a time as they become free.

22. **How do you test SQLAlchemy migrations in CI?**
    `.github/workflows/ci.yml` spins up a real `postgres:16-alpine` service container and runs `alembic upgrade head`, `alembic downgrade base`, and `alembic upgrade head` again before running `pytest` — catching reversible-migration mistakes early.

23. **How do you handle timezones and daylight saving time in cron schedules?**
    All internal timestamps are stored in UTC. `app/scheduler/cron.py` parses cron expressions in the schedule's configured IANA timezone via Python's `zoneinfo`, computes the next local occurrence using `croniter`, then converts it strictly to UTC before persisting `next_run_at`.

24. **What are the misfire policies and when would you pick each?**
    - `skip`: ignore missed runs and advance to the next future occurrence (e.g., transient health checks).
    - `run_once`: fire a single catch-up run regardless of how many were missed (e.g., daily report generation).
    - `catch_up`: backfill missed occurrences up to `scheduler_max_catchup_runs` (e.g., partitioned ETL batches).

25. **How does cooperative task cancellation work?**
    Cancelling a `PENDING`/`QUEUED` run updates DB status immediately so workers skip it. For a `RUNNING` job, cancelling sets status to `CANCELLED`; handlers periodically call `ctx.check_control_signals()`, which queries DB cancellation status and checks `time.monotonic() >= deadline_monotonic`, raising `TaskCancelledError` or `TaskExecutionTimeoutError`.

26. **What happens in the rate limiter if an attacker spoofs thousands of source IPs?**
    In Phase 9 I added stale-key pruning (`max_keys=10_000`) to `SlidingWindowRateLimiter` in `app/core/rate_limit.py` so expired buckets are dropped when dict size exceeds the threshold. For multi-replica horizontal API scaling, the next step is moving the limiter state to Redis (`INCR` + `EXPIRE` or Lua sliding window).

27. **Why does `compute_metrics_summary` need refactoring at millions of runs?**
    Currently `compute_metrics_summary()` loads matching `JobRun` rows into Python memory to bucket counts and compute averages. That is clean and fast for thousands of runs, but at millions of rows it should be pushed down into SQL `GROUP BY` / `AVG` / `COUNT(*) FILTER (WHERE ...)` queries plus indexed partial scans.

28. **How do you handle public cloud deployment when free tiers sleep and lack workers?**
    I researched Render, Neon, Upstash, Cloudflare Pages, Vercel, and Oracle Cloud. Since card-free PaaS tiers don't offer always-on Celery workers, I implemented an honest, read-only public demo mode (`VITE_DEMO_MODE=true`) for Cloudflare Pages (unlimited bandwidth, commercial use allowed, no card) while documenting local Docker Compose for the full distributed stack and `render.yaml` for optional control-plane hosting.

29. **How would you scale JobFlow to 10,000 jobs/second?**
    Replace polling SQLite/single Postgres with partitioned `job_runs` tables + read replicas, move `compute_metrics_summary` to SQL/Prometheus rollups, switch rate limiting to Redis, shard Celery workers by queue (`critical`, `io`, `cpu`) with autoscaling on queue depth metrics, add PgBouncer connection pooling, and emit OpenTelemetry traces across API → outbox → worker hops.

30. **What was the trickiest bug you hit while building JobFlow?**
    Two stand out: (a) SQLAlchemy's `expire_on_commit=False` identity map caused API tests to read stale `JobRun(status=PENDING)` instances after `execute_job_run` updated the row in a separate session (`expire_all()` resolved it); and (b) Alembic downgrade `KeyError` from double-prefixed constraint names on PostgreSQL/SQLite migrations (`drop_constraint` needed unprefixed naming).
