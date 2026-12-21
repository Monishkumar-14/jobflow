"""Reproducible local benchmark harness for JobFlow (1, 2, and 3 workers).

Runs against an isolated temporary SQLite database (WAL mode, busy_timeout=15000ms)
using an in-process queue and real worker executor + heartbeat + RecoveryService code.
Because PostgreSQL, Redis, and Docker may not be present on all dev laptops, this
measures JobFlow's actual Python scheduling/execution/recovery logic with zero
fabricated numbers.

Usage (from repo root):
    backend\\.venv\\Scripts\\python.exe benchmarks/run_local_benchmark.py
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import queue
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import fmean

# Add backend package to import path.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.config import Settings
from app.db.base import Base
from app.models import (
    Job,
    JobRun,
    JobType,
    RunStatus,
    User,
    UserRole,
    Worker,
    WorkerStatus,
)
from app.recovery.service import RecoveryService
from app.workers.executor import execute_job_run
from app.workers.heartbeat import register_worker
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker


def _create_isolated_engine(db_path: Path):
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=15000")
        cur.close()

    Base.metadata.create_all(engine)
    return engine


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((pct / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def run_batch_benchmark(
    *,
    job_count: int,
    worker_count: int,
    step_delay_seconds: float,
    iterations: int,
) -> dict:
    """Enqueue `job_count` runs and drain them across `worker_count` concurrent threads."""
    with tempfile.TemporaryDirectory(prefix="jobflow_bench_") as tmp_dir:
        db_path = Path(tmp_dir) / "bench.db"
        engine = _create_isolated_engine(db_path)
        sf = sessionmaker(
            bind=engine,
            class_=Session,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

        # Register user, job template, and workers.
        with sf() as db:
            user = User(
                email=f"bench-{uuid.uuid4().hex[:6]}@jobflow.local",
                full_name="Benchmark Runner",
                password_hash="not-used-for-login",
                role=UserRole.DEVELOPER,
            )
            db.add(user)
            db.flush()
            job = Job(
                owner_id=user.id,
                name="bench-compute",
                job_type=JobType.LONG_RUNNING_COMPUTATION,
                priority=5,
                max_retries=1,
                payload={
                    "iterations": iterations,
                    "steps": 1,
                    "step_delay_seconds": step_delay_seconds,
                },
            )
            db.add(job)
            db.commit()
            job_id = job.id

        workers = [
            register_worker(
                sf, worker_name=f"bench-w-{i + 1}", concurrency=1, queues=["medium"]
            )
            for i in range(worker_count)
        ]

        # Seed all pending runs with scheduled_for timestamps.
        scheduled_at = datetime.now(UTC)
        run_ids: list[uuid.UUID] = []
        work_queue: queue.Queue[uuid.UUID] = queue.Queue()
        with sf() as db:
            runs = [
                JobRun(
                    job_id=job_id,
                    status=RunStatus.PENDING,
                    attempt=1,
                    priority=5,
                    scheduled_for=scheduled_at,
                )
                for _ in range(job_count)
            ]
            db.add_all(runs)
            db.commit()
            for r in runs:
                run_ids.append(r.id)
                work_queue.put(r.id)

        lock = threading.Lock()
        per_worker_count: dict[str, int] = {w.name: 0 for w in workers}
        per_worker_busy_s: dict[str, float] = {w.name: 0.0 for w in workers}

        bench_start = time.perf_counter()

        def _worker_loop(worker: Worker) -> None:
            while True:
                try:
                    run_id = work_queue.get_nowait()
                except queue.Empty:
                    break
                t0 = time.perf_counter()
                res = execute_job_run(
                    job_run_id=run_id,
                    worker_name=worker.name,
                    worker_id=worker.id,
                    session_factory=sf,
                )
                busy = time.perf_counter() - t0
                if res["status"] == RunStatus.COMPLETED.value:
                    with lock:
                        per_worker_count[worker.name] += 1
                        per_worker_busy_s[worker.name] += busy
                work_queue.task_done()

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futs = [pool.submit(_worker_loop, w) for w in workers]
            for f in futs:
                f.result()

        wall_seconds = time.perf_counter() - bench_start

        # Read back scheduling delays and execution durations from persisted DB records.
        sched_delays_ms: list[float] = []
        exec_latencies_ms: list[float] = []
        completed = 0
        with sf() as db:
            persisted = db.query(JobRun).all()
            for r in persisted:
                if r.status == RunStatus.COMPLETED:
                    completed += 1
                if r.started_at is not None and r.scheduled_for is not None:
                    s_at = (
                        r.started_at.astimezone(UTC)
                        if r.started_at.tzinfo
                        else r.started_at.replace(tzinfo=UTC)
                    )
                    sch = (
                        r.scheduled_for.astimezone(UTC)
                        if r.scheduled_for.tzinfo
                        else r.scheduled_for.replace(tzinfo=UTC)
                    )
                    sched_delays_ms.append(
                        max(0.0, (s_at - sch).total_seconds() * 1000.0)
                    )
                if r.duration_ms is not None:
                    exec_latencies_ms.append(float(r.duration_ms))

        engine.dispose()

        total_busy_s = sum(per_worker_busy_s.values())
        utilization_pct = (
            round((total_busy_s / (worker_count * wall_seconds)) * 100.0, 2)
            if wall_seconds > 0
            else 0.0
        )

        return {
            "jobs": job_count,
            "workers": worker_count,
            "completed": completed,
            "wall_seconds": round(wall_seconds, 3),
            "throughput_jobs_per_sec": round(completed / wall_seconds, 2)
            if wall_seconds
            else 0.0,
            "scheduling_delay_avg_ms": round(fmean(sched_delays_ms), 2)
            if sched_delays_ms
            else 0.0,
            "scheduling_delay_p95_ms": _percentile(sched_delays_ms, 95),
            "exec_latency_avg_ms": round(fmean(exec_latencies_ms), 2)
            if exec_latencies_ms
            else 0.0,
            "exec_latency_p95_ms": _percentile(exec_latencies_ms, 95),
            "worker_utilization_pct": utilization_pct,
            "worker_distribution": per_worker_count,
        }


def run_failure_recovery_benchmark() -> dict:
    """Measure detection + lease recovery + healthy-worker re-execution latency."""
    with tempfile.TemporaryDirectory(prefix="jobflow_rec_bench_") as tmp_dir:
        db_path = Path(tmp_dir) / "recovery.db"
        engine = _create_isolated_engine(db_path)
        sf = sessionmaker(
            bind=engine,
            class_=Session,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

        dead_worker = register_worker(
            sf, worker_name="dead-w", concurrency=1, queues=["high"]
        )
        healthy_worker = register_worker(
            sf, worker_name="healthy-w", concurrency=1, queues=["high"]
        )
        now = datetime.now(UTC)

        with sf() as db:
            user = User(
                email="rec@jobflow.local",
                full_name="Recovery Bench",
                password_hash="not-used",
                role=UserRole.DEVELOPER,
            )
            db.add(user)
            db.flush()
            job = Job(
                owner_id=user.id,
                name="recoverable-job",
                job_type=JobType.NOOP,
                priority=8,
                max_retries=2,
            )
            db.add(job)
            db.flush()
            # Simulate worker crash: stale heartbeat + expired RUNNING lease.
            dw = db.get(Worker, dead_worker.id)
            assert dw is not None
            dw.status = WorkerStatus.BUSY
            dw.active_tasks = 1
            dw.last_heartbeat_at = now - timedelta(seconds=120)

            run = JobRun(
                job_id=job.id,
                status=RunStatus.RUNNING,
                attempt=1,
                priority=8,
                worker_id=dead_worker.id,
                lease_owner_worker_id=dead_worker.id,
                lease_expires_at=now - timedelta(seconds=10),
                started_at=now - timedelta(seconds=70),
            )
            db.add(run)
            db.commit()
            run_id = run.id

        cfg = Settings(environment="testing", worker_heartbeat_timeout_seconds=30.0)
        svc = RecoveryService(session_factory=sf, settings=cfg)

        t0 = time.perf_counter()
        cycle = svc.run_cycle(now=now)
        res = execute_job_run(
            job_run_id=run_id,
            worker_name=healthy_worker.name,
            worker_id=healthy_worker.id,
            session_factory=sf,
        )
        total_recovery_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        engine.dispose()

        return {
            "dead_workers_marked": cycle.dead_workers_marked,
            "orphaned_runs_recovered": cycle.orphaned_runs_recovered,
            "final_status": res["status"],
            "recovery_and_reexec_ms": total_recovery_ms,
        }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="JobFlow reproducible local benchmark harness."
    )
    parser.add_argument(
        "--counts",
        default="100,500,1000",
        help="Comma-separated job counts (default: 100,500,1000).",
    )
    parser.add_argument(
        "--workers",
        default="1,2,3",
        help="Comma-separated worker counts (default: 1,2,3).",
    )
    parser.add_argument(
        "--step-delay",
        type=float,
        default=0.015,
        help="Simulated per-job step sleep in seconds (default: 0.015).",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=2000,
        help="Simulated CPU loop iterations per job (default: 2000).",
    )
    parser.add_argument(
        "--output",
        default="benchmarks/results/latest.json",
        help="Output JSON path.",
    )
    args = parser.parse_args()

    counts = [int(c.strip()) for c in args.counts.split(",") if c.strip()]
    worker_counts = [int(w.strip()) for w in args.workers.split(",") if w.strip()]

    results = []
    for count in counts:
        for wc in worker_counts:
            print(f"Running benchmark: jobs={count}, workers={wc} ...", flush=True)
            row = run_batch_benchmark(
                job_count=count,
                worker_count=wc,
                step_delay_seconds=args.step_delay,
                iterations=args.iterations,
            )
            results.append(row)
            print(
                f"  -> wall={row['wall_seconds']}s, "
                f"tput={row['throughput_jobs_per_sec']} jobs/s, "
                f"exec_avg={row['exec_latency_avg_ms']}ms, "
                f"util={row['worker_utilization_pct']}%",
                flush=True,
            )

    print("Running worker-crash recovery benchmark ...", flush=True)
    recovery = run_failure_recovery_benchmark()
    print(f"  -> recovery={recovery}", flush=True)

    payload = {
        "timestamp": datetime.now(UTC).isoformat(),
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "database": "SQLite (temp file, WAL mode, busy_timeout=15000ms)",
            "queue": "in-process queue.Queue (no Redis/Docker installed locally)",
            "step_delay_seconds": args.step_delay,
            "iterations_per_job": args.iterations,
        },
        "benchmarks": results,
        "failure_recovery": recovery,
    }

    out_path = REPO_ROOT / args.output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved results to {out_path}")

    print(
        "\n| Jobs | Workers | Wall (s) | Throughput (jobs/s) | Sched Delay avg/p95 (ms) | "
        "Exec Latency avg/p95 (ms) | Utilization (%) |"
    )
    print("| ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in results:
        print(
            f"| {r['jobs']} | {r['workers']} | {r['wall_seconds']} | "
            f"{r['throughput_jobs_per_sec']} | "
            f"{r['scheduling_delay_avg_ms']} / {r['scheduling_delay_p95_ms']} | "
            f"{r['exec_latency_avg_ms']} / {r['exec_latency_p95_ms']} | "
            f"{r['worker_utilization_pct']}% |"
        )


if __name__ == "__main__":
    main()
