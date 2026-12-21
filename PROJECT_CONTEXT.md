# JobFlow — Project Context

> Living architectural document tracking the complete project vision, design decisions, conventions, and phase-by-phase progress.

---

## 1. Project Vision

**JobFlow** is a production-inspired, open-source distributed job scheduling and workflow orchestration platform modeled after Apache Airflow, Celery, and enterprise schedulers. Built for zero-cost local development and free-tier showcase deployment targeting SDE, Backend Engineer, and DevOps portfolio roles.

---

## 2. Phase Status Tracker (All 10 Phases Complete)

| Phase | Name | Status | Notes |
| --- | --- | --- | --- |
| **1** | Backend foundation | **Complete** | FastAPI, SQLAlchemy 2.0, PostgreSQL + Alembic (`0001`), Job CRUD, `/health`, Docker Compose |
| **2** | Authentication & authorization | **Complete** | Argon2id, JWT rotation & reuse detection, RBAC (`admin`/`developer`/`viewer`), `audit_logs` (`0002`) |
| **3** | Custom scheduling engine | **Complete** | Python scheduler, `croniter` + `zoneinfo` UTC, priority, `FOR UPDATE SKIP LOCKED`, misfire policies (`0003`) |
| **4** | Distributed worker system | **Complete** | Celery + Redis, priority queues, transactional outbox, 5 safe handlers, heartbeats, 3 Docker workers (`0004`) |
| **5** | DAG workflow engine | **Complete** | Workflow/Node/Dependency/Run/NodeRun (`0005`), Kahn's topo sort, parallel dispatch, React Flow graph payloads |
| **6** | Fault tolerance & recovery | **Complete** | Exponential backoff + jitter, retryable vs permanent, DLQ, leases, crash recovery, manual retry APIs (`0006`) |
| **7** | Frontend dashboard | **Complete** | React 18, TS, Vite, Tailwind, React Router, TanStack Query, Recharts, React Flow, 11 pages, dark/light themes, Nginx Docker image |
| **8** | Real-time monitoring & observability | **Complete** | Authenticated SSE (`/stream/events`, `/stream/job-runs/{id}/logs`), Prometheus `/metrics`, JSON `/metrics/summary`, `/health/live`, `/health/ready`, JSON log redaction + `request_id`/`job_run_id`, optional Compose `monitoring` profile |
| **9** | Production engineering, testing & DevOps | **Complete** | Security audit & fixes, multi-stage non-root Dockerfiles, hardened Compose, 7-stage GitHub Actions CI, Locust + reproducible 100/500/1000-job benchmarks, `docs/ARCHITECTURE.md` & `docs/BENCHMARKS.md` |
| **10** | Free deployment, verification & portfolio | **Complete (`v1.0.0`)** | Production templates (`.env.production.example`, `render.yaml`, `vercel.json`, `_redirects`), read-only `VITE_DEMO_MODE=true` demo mode, MIT `LICENSE`, `docs/DEPLOYMENT.md`, `docs/INTERVIEW_GUIDE.md` (30 Q&As), `docs/PORTFOLIO.md`, full 21-section `README.md` |

---

## 3. Verification Results (`v1.0.0`)

- **Backend formatting:** `ruff format --check backend/app backend/tests backend/alembic` — **103 files already formatted**
- **Backend lint:** `ruff check backend/app backend/tests backend/alembic benchmarks/locustfile.py benchmarks/run_local_benchmark.py` — **All checks passed**
- **Backend tests:** `pytest backend/tests` — **69 passed, 1 warning** (82.14s; includes Alembic `upgrade`/`downgrade` migration tests, RBAC, scheduler, workers, DAG workflows, fault tolerance, observability, security, and E2E; warning is Starlette `httpx` deprecation)
- **Frontend lint:** `npm run lint` (`eslint .`) — **Passed**
- **Frontend typecheck:** `npm run typecheck` (`tsc --noEmit`) — **Passed**
- **Frontend tests:** `npm run test` (`vitest run`) — **6 passed** (11.55s)
- **Frontend demo build (`VITE_DEMO_MODE=true`):** `npm run build` — **Passed** (`dist/assets/index-CqC5YUi6.js`)
- **Frontend production build:** `npm run build` — **Passed** (`dist/assets/index-DiSs4umS.js`; pre-existing >500 kB chunk advisory)
- **YAML & JSON validation:** `docker-compose.yml`, `render.yaml`, `.github/workflows/ci.yml`, `frontend/vercel.json`, Grafana dashboard JSON, and `benchmarks/results/latest.json` all parsed cleanly
- **Secret scan:** `0` real secrets found (1 regex hit on literal placeholder comment `# Example: postgresql+psycopg://<user>:<password>@<host>/<db>?sslmode=require` in `.env.production.example:20`)
- **Benchmarks (local SQLite WAL + in-process queue):** `100`, `500`, and `1000` jobs across `1`, `2`, and `3` workers (`18.76 → 24.10 → 29.17 jobs/s` at 1000 jobs) + crash recovery (`99.06 ms`); saved in `benchmarks/results/latest.json` and `docs/BENCHMARKS.md`

---

## 4. Deployment Status & Remaining Limitations

- **Cloud deployment status:** **Not yet deployed** (requires the user's personal GitHub, Cloudflare Pages, Neon, or Render accounts — no paid services activated).
- **Unverified locally:** Full Docker Compose runtime (`docker compose up --build`, `--profile monitoring`), live PostgreSQL 16 + Redis 7 + Celery worker execution, and Locust against a networked stack — **`docker` / `docker compose` are not installed on this Windows machine**. GitHub Actions CI (`ci.yml`) is configured to run PostgreSQL 16 + Redis 7 service containers and multi-stage Docker builds upon push.
- **Scale limitations tracked for future work:** Single-instance in-memory rate limiter (move to Redis for multi-replica API); `compute_metrics_summary` loads `JobRun` rows into Python memory (push down to SQL `GROUP BY` at high volume).

---

## 5. Manual Steps Required (User Action)

1. **Initialize Git & push to GitHub:**
   ```powershell
   git init
   git add .
   git commit -m "feat: JobFlow v1.0.0 distributed job scheduling platform"
   git branch -M main
   git remote add origin https://github.com/<your-username>/jobflow.git
   git push -u origin main
   ```
   *(Verify `.env` and `backend/jobflow_dev.db` are ignored by `.gitignore` before committing.)*
2. **Verify GitHub Actions CI:** Confirm all 7 stages pass (including PostgreSQL 16 + Redis 7 Alembic/pytest and multi-stage Docker builds).
3. **Verify Docker Compose locally** on a machine with Docker Desktop installed (`docker compose --profile monitoring up --build -d`), run Locust (`benchmarks/locustfile.py`), and capture dashboard PNGs into `docs/screenshots/`.
4. **Deploy zero-cost read-only public demo** to **Cloudflare Pages** (`frontend`, `npm run build`, output `dist`, `VITE_DEMO_MODE=true`) per [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
5. *(Optional)* Deploy the control-plane API to **Render Free + Neon Free** using `render.yaml` and `.env.production.example` (note Render Free sleeps after 15 min and excludes background workers).
