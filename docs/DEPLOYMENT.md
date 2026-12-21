# JobFlow Zero-Cost Free-Tier Deployment Strategy

This document captures **actual researched free-tier limits** (verified December 2026) so you never get surprised by hidden paywalls, sleeping services, or missing background worker support.

---

## 1. Free-Tier Provider Comparison

| Layer | Provider | Free Tier Limits | Credit Card Required? | Always-On Workers? | Sleep / Cold Start |
| --- | --- | --- | --- | --- | --- |
| **Frontend (Recommended)** | **Cloudflare Pages** | Unlimited static bandwidth, 500 builds/month, 25 MiB/file, commercial use allowed | No | N/A (static) | None (edge CDN) |
| **Frontend (Alternative)** | **Vercel Hobby** | 100 GB bandwidth/month, personal/non-commercial only | No | N/A (static) | None (edge CDN) |
| **Backend API** | **Render Free Web Service** | 512 MB RAM, 750 free instance hrs/month | **No** to start | **NO** (paid from \$7/mo) | Sleeps after **15 min** idle (~1 min cold start) |
| **PostgreSQL** | **Neon Free Tier** | 1 GB storage/project, 100 CU-hrs/month, built-in pooling (up to 10k pooled conns), 5 GB egress | **No** | Serverless DB | Scales to zero after **5 min** idle |
| **Redis Broker** | **Upstash Redis Free** | 1 DB, 250 MB storage, 500,000 cmds/month, 10 GB bandwidth | **No** | Managed serverless | Always reachable over TLS (`rediss://`) |
| **Optional Full-Stack VM** | **Oracle Cloud Always Free** | Up to **2 OCPUs / 12 GB RAM** Arm Ampere A1 + 2 AMD Micro VMs | **Yes** (verification hold) | **Yes** | Idle reclamation if <20% utilization for 7 days; frequent *"out of host capacity"* |

> **Architectural Reality Check:**
> Because **no truly card-free PaaS offers always-running background workers + schedulers**, attempting to run JobFlow's custom polling scheduler and 3 Celery workers on Render's free web tier will silently stall whenever the container sleeps.
> **Recommended zero-cost strategy (zero credit card, zero surprise bills):**
> 1. **Public Read-Only Portfolio Demo** on **Cloudflare Pages** (`VITE_DEMO_MODE=true`) — clearly labelled simulated data, read-only, instant global load, zero sleep, zero cost.
> 2. **Optional Free API Deployment** on **Render Free + Neon Free + Upstash Free** using [render.yaml](../render.yaml) and [.env.production.example](../.env.production.example) (note cold starts & no background Celery workers).
> 3. **Complete Distributed System** (PostgreSQL 16 + Redis 7 + API + Scheduler + 3 Celery Workers + Nginx + optional Prometheus/Grafana) via local **Docker Compose**.

---

## 2. Option A: Deploy Public Read-Only Demo to Cloudflare Pages (\$0, No Card)

1. Push this repository to GitHub (see manual steps in `PROJECT_CONTEXT.md`).
2. Sign in to Cloudflare Dashboard → **Workers & Pages** → **Create** → **Pages** → **Connect to Git**.
3. Configure build settings:
   - **Root directory:** `frontend`
   - **Build command:** `npm run build`
   - **Build output directory:** `dist`
4. Add environment variables:
   - `VITE_DEMO_MODE` = `true`
   - `VITE_API_URL` = *(leave empty)*
5. Deploy. `frontend/public/_redirects` automatically handles React Router SPA fallbacks.

Every dashboard screen clearly renders the amber banner:
> *"Public Demo Mode — Showing clearly labelled simulated sample data (read-only). Run `docker compose --profile monitoring up` locally for live distributed execution."*

All mutating endpoints (`POST`, `PUT`, `DELETE`) are blocked client-side with an explicit read-only message.

---

## 3. Option B: Deploy Control-Plane API to Render Free + Neon Free (\$0, No Card)

1. Create a free PostgreSQL database on [Neon](https://neon.tech) and copy the connection string with `sslmode=require` (prepend `postgresql+psycopg://`).
2. *(Optional)* Create a free Redis DB on [Upstash](https://upstash.com) and copy its TLS `rediss://` URL.
3. In Render, deploy using the included [render.yaml](../render.yaml) blueprint.
4. Set secret environment variables in Render (`DATABASE_URL`, `REDIS_URL`, `CORS_ORIGINS=["https://<your-pages-app>.pages.dev"]`). `JWT_SECRET_KEY` and `METRICS_BEARER_TOKEN` are auto-generated.
5. Set `VITE_API_URL=https://<your-service>.onrender.com` and `VITE_DEMO_MODE=false` in Cloudflare Pages, then rebuild.

> **Important Production Warning:**
> - Protect `/metrics` with `METRICS_BEARER_TOKEN` (already constant-time checked via `secrets.compare_digest`).
> - Do **not** expect Celery workers or cron polling to run on Render Free. For real distributed worker execution, use Docker Compose locally or an always-on VM (e.g., Oracle Always Free if you are comfortable providing a verification card).

---

## 4. Deployment Status on This Machine

- **Live cloud deployment status:** **Not yet deployed** (requires the user's personal GitHub, Cloudflare Pages, Neon, or Render accounts and explicit authorization).
- **Local Docker status:** **Unverified locally** (`docker` / `docker compose` are not installed on this Windows machine).
