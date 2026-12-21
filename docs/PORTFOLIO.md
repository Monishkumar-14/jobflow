# JobFlow Portfolio, Resume & Demo Material

---

## Resume Project Entry

**JobFlow — Distributed Job Scheduling & DAG Workflow Orchestration Platform**
*Python 3.12 · FastAPI · SQLAlchemy 2.0 · PostgreSQL 16 · Redis · Celery · React 18 · TypeScript · React Flow · Docker · Prometheus · Grafana · GitHub Actions*

- Engineered a distributed job scheduler with a **custom Python cron engine** (`croniter`, `zoneinfo` UTC), PostgreSQL `FOR UPDATE SKIP LOCKED` locking, priority routing (`critical` → `low`), and a **transactional outbox** bridging PostgreSQL and Celery/Redis to guarantee reliable dispatch without dual-write drift.
- Built a **DAG workflow engine** using **Kahn's topological sort** ($O(V+E)$) to reject cycles, dispatch independent nodes in parallel, propagate failures transitively (`BLOCKED`), and render interactive execution graphs via **React Flow**.
- Implemented **fault tolerance & RBAC security** featuring exponential backoff with jitter, execution leases, worker-crash recovery, dead-letter queues (DLQ), **Argon2id** hashing, rotating JWTs, allowlisted Pydantic-validated handlers, and constant-time protected **Prometheus** metrics.
- Delivered an **observability & CI/CD pipeline** with authenticated **SSE live log streaming**, structured JSON logs with secret redaction, multi-stage non-root Docker builds, a **7-stage GitHub Actions CI** (PostgreSQL 16 + Redis 7 service containers), and **69 passing backend + 6 frontend tests**.

---

## Verified Achievements (With Honest Caveats)

- **Throughput scaling (local SQLite WAL + in-process queue, 8-core Windows 11):** `1,000` jobs scaled from **`18.76` → `24.10` → `29.17 jobs/s`** (`1.55×` speedup) going from `1` → `2` → `3` concurrent workers *(note: SQLite single-writer contention increased per-job latency under concurrency; Docker/PostgreSQL benchmarks remain to be executed on a Docker-enabled host)*.
- **Crash recovery latency (local SQLite benchmark):** Worker heartbeat failure detection + lease recovery + healthy-worker re-execution completed in **`99.06 ms`** *(excludes live `30s` heartbeat timeout + `5s` poll interval)*.
- **Security audit:** Resolved high-cardinality Prometheus 404 label DoS (`__unmatched__`), added `secrets.compare_digest` bearer checks, migrated Nginx frontend to non-root unprivileged UID `101`, added stale-key rate-limit pruning, and verified **`0` committed secrets**.

---

## LinkedIn Project Description

> Built **JobFlow**, an open-source distributed job scheduling and DAG workflow orchestration platform inspired by Apache Airflow and Celery.
>
> Key engineering highlights:
> • Custom multi-replica-safe Python scheduler (`FOR UPDATE SKIP LOCKED`, UTC/IANA timezones, misfire policies)
> • Transactional Outbox + Redis/Celery priority queues with atomic CAS execution leases
> • DAG engine (Kahn's algorithm) with parallel wave execution, transitive failure blocking & React Flow visualization
> • Fault tolerance: exponential backoff with jitter, dead-letter queue (DLQ), crash recovery & cooperative cancellation
> • Security: Argon2id, rotating JWTs, RBAC (`admin`/`developer`/`viewer` + grants), allowlisted handlers & JSON log secret redaction
> • Observability & DevOps: authenticated SSE live logs, Prometheus + Grafana dashboards, multi-stage non-root Docker builds & 7-stage GitHub Actions CI (PostgreSQL 16 + Redis 7 service containers)
>
> Benchmarks, architecture diagrams, and full technical documentation are included in the repository.

---

## GitHub Repository Description & Topics

- **Description (135 chars):** `Distributed job scheduling & DAG workflow orchestration platform built with FastAPI, PostgreSQL, Redis, Celery, React Flow & Prometheus.`
- **Suggested Topics:** `python` `fastapi` `celery` `redis` `postgresql` `sqlalchemy` `alembic` `dag` `job-scheduler` `distributed-systems` `react` `typescript` `react-flow` `prometheus` `grafana` `docker` `github-actions` `devops`

---

## 3-Minute Demonstration Video Script

| Timestamp | Visual | Talking Point |
| --- | --- | --- |
| `0:00 – 0:25` | Architecture Mermaid diagram in `README.md` | Introduce JobFlow: Airflow/Celery-inspired scheduler built on FastAPI, PostgreSQL, Redis/Celery, React Flow, and Prometheus. |
| `0:25 – 0:55` | Login → **Dashboard Overview** | Show live SSE badge, KPIs, queue backlog, throughput, and DLQ/recovery stats. Note Argon2id + rotating JWT + RBAC. |
| `0:55 – 1:25` | **All Jobs** → click **Trigger Run** → **Executions → Logs** | Trigger an allowlisted job (`sample_report` or `long_running_computation`) and watch live SSE execution logs stream in real time. |
| `1:25 – 2:00` | **Workflow Builder** (`nightly-etl-pipeline`) | Show the diamond DAG (`extract_csv` → `calc_stats` & `gen_report` → `archive_backup`). Explain Kahn's cycle detection & parallel execution. |
| `2:00 – 2:25` | **Workers** + **Schedules** | Show `worker-1..3` heartbeats and cron schedule with timezone conversion (`UTC` / `Asia/Kolkata`) + misfire policy. |
| `2:25 – 2:50` | `docs/BENCHMARKS.md` + `ci.yml` | Share measured `1/2/3`-worker scaling (`18.76 → 29.17 jobs/s`), `99.06 ms` recovery benchmark, and 7-stage GitHub Actions CI. |
| `2:50 – 3:00` | Closing card | Summarize zero-cost reproducibility via `docker compose --profile monitoring up` and link to GitHub repo. |
