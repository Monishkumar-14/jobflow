# JobFlow Benchmark Results & Load Testing Guide

All metrics below were **actually measured** on this development machine using [run_local_benchmark.py](../benchmarks/run_local_benchmark.py). Raw JSON output is saved at [latest.json](../benchmarks/results/latest.json).

---

## Test Environment

| Property | Value |
| --- | --- |
| Timestamp (UTC) | `2026-12-21T12:58:35Z` |
| OS | Windows 11 (`10.0.26300-SP0`) |
| Python | `3.12.10` |
| CPU Cores | `8` |
| Database | Isolated temporary SQLite file (`WAL` mode, `busy_timeout=15000ms`) |
| Queue | In-process `queue.Queue` (Docker, PostgreSQL, and Redis are not installed locally) |
| Workload | `JobType.LONG_RUNNING_COMPUTATION` (`iterations=2000`, `steps=1`, `step_delay_seconds=0.015`) |

> **Honesty & Caveat Note:**
> 1. These numbers benchmark JobFlow's real Python `execute_job_run`, lease claim/release, execution logging, heartbeat bookkeeping, and `RecoveryService` code paths — **not** networked PostgreSQL + Redis + Celery Docker containers.
> 2. During the `100`- and `500`-job runs, the local `pytest` suite and Vite frontend production build ran concurrently in the background, adding CPU contention compared to the `1000`-job runs (which finished after the other tasks exited).
> 3. Notice how per-job `exec_latency_avg_ms` rises slightly as worker count increases (`43.82ms` → `68.75ms` → `84.62ms` on 1000 jobs) because **SQLite serializes concurrent writers**. In Docker/production, PostgreSQL row-level locking removes that global writer bottleneck.

---

## Throughput, Latency & Worker Scaling (1 vs 2 vs 3 Workers)

| Jobs | Workers | Completed | Wall Time (s) | Throughput (jobs/s) | Speedup vs 1w | Sched Delay avg / p95 (ms) | Exec Latency avg / p95 (ms) | Worker Utilization | Distribution |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 100 | 1 | 100 | 9.831 | 10.17 | 1.00× | 6,285.49 / 9,350.61 | 58.92 / 119.73 | 99.72% | `w1: 100` |
| 100 | 2 | 100 | 7.899 | 12.66 | 1.24× | 3,958.13 / 7,567.81 | 124.22 / 259.33 | 99.69% | `w1: 50, w2: 50` |
| 100 | 3 | 100 | 5.382 | 18.58 | 1.83× | 3,093.63 / 5,226.61 | 119.63 / 309.40 | 99.47% | `w1: 37, w2: 34, w3: 29` |
| 500 | 1 | 500 | 52.427 | 9.54 | 1.00× | 27,786.70 / 51,291.90 | 82.73 / 180.51 | 99.89% | `w1: 500` |
| 500 | 2 | 500 | 35.959 | 13.90 | 1.46× | 17,341.47 / 34,409.86 | 113.98 / 199.96 | 99.87% | `w1: 249, w2: 251` |
| 500 | 3 | 500 | 29.673 | 16.85 | 1.77× | 17,231.32 / 28,760.97 | 138.43 / 341.65 | 99.87% | `w1: 168, w2: 167, w3: 165` |
| 1000 | 1 | 1000 | 53.313 | 18.76 | 1.00× | 28,104.03 / 51,088.28 | 43.82 / 61.34 | 99.93% | `w1: 1000` |
| 1000 | 2 | 1000 | 41.498 | 24.10 | 1.28× | 22,258.04 / 40,087.14 | 68.75 / 133.65 | 99.93% | `w1: 497, w2: 503` |
| 1000 | 3 | 1000 | 34.287 | 29.17 | 1.55× | 17,694.88 / 32,866.38 | 84.62 / 180.57 | 99.91% | `w1: 301, w2: 348, w3: 351` |

---

## Worker Failure & Recovery Benchmark

Simulated a crashed worker (`status=BUSY`, heartbeat stale by `120s`) holding a `RUNNING` lease expired by `10s`:

| Metric | Measured Value |
| --- | --- |
| Dead workers marked offline | `1` |
| Orphaned runs recovered | `1` |
| Final job run status after reassignment | `completed` |
| Detection + lease recovery + healthy-worker re-execution | **`99.06 ms`** |

*(In a live deployment, end-to-end recovery time also includes `worker_heartbeat_timeout_seconds` [default `30s`] + one scheduler poll cycle [default `5s`].)*

---

## Reproducible Benchmark Commands

### Local Python Benchmark (no Docker required)

```powershell
# Default matrix: 100, 500, 1000 jobs across 1, 2, 3 workers
backend\.venv\Scripts\python.exe benchmarks\run_local_benchmark.py --counts 100,500,1000 --workers 1,2,3 --step-delay 0.015 --iterations 2000
```

### Live Distributed Load Test with Locust (requires Docker Compose stack)

```powershell
# 1. Start the full stack
docker compose up --build -d

# 2. Install Locust in an environment with pip/uv and run headless
pip install locust
locust -f benchmarks/locustfile.py --host http://localhost:8000 `
  --headless -u 20 -r 5 --run-time 60s --csv benchmarks/results/locust
```
