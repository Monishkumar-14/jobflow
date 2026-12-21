"""Real-time DB-backed telemetry summary and Prometheus exposition metrics."""

from datetime import UTC, datetime, timedelta
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models.enums import DeadLetterStatus, OutboxStatus, RunStatus, UserRole, WorkerStatus
from app.models.job import Job
from app.models.job_access import JobAccess
from app.models.job_run import JobRun
from app.models.outbox_event import OutboxEvent
from app.models.recovery import DeadLetterJob, RecoveryEvent
from app.models.user import User
from app.models.worker import Worker

# Process-level HTTP instrumentation (low-cardinality labels only — never IDs or emails).
HTTP_REGISTRY = CollectorRegistry()
HTTP_REQUESTS_TOTAL = Counter(
    "jobflow_http_requests_total",
    "Total HTTP requests handled by the JobFlow API.",
    ["method", "path_template", "status_code"],
    registry=HTTP_REGISTRY,
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "jobflow_http_request_duration_seconds",
    "HTTP request latency distribution in seconds.",
    ["method", "path_template"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
    registry=HTTP_REGISTRY,
)


def compute_metrics_summary(
    db: Session,
    *,
    current_user: User | None = None,
) -> dict[str, Any]:
    """Compute live JobFlow observability metrics from persisted DB state."""
    now = datetime.now(UTC)
    one_hour_ago = now - timedelta(hours=1)
    one_day_ago = now - timedelta(hours=24)

    # Optional RBAC scoping for API callers; None means system-wide (Prometheus / Admin).
    job_filter = None
    if current_user is not None and current_user.role == UserRole.DEVELOPER:
        job_filter = Job.owner_id == current_user.id
    elif current_user is not None and current_user.role == UserRole.VIEWER:
        grant_exists = exists().where(
            JobAccess.job_id == Job.id,
            JobAccess.user_id == current_user.id,
        )
        job_filter = (Job.owner_id == current_user.id) | grant_exists

    jobs_stmt = select(func.count()).select_from(Job)
    if job_filter is not None:
        jobs_stmt = jobs_stmt.where(job_filter)
    total_jobs = int(db.scalar(jobs_stmt) or 0)

    def _run_base():
        stmt = select(JobRun)
        if job_filter is not None:
            stmt = stmt.join(Job, JobRun.job_id == Job.id).where(job_filter)
        return stmt

    runs = list(db.scalars(_run_base()).all())

    status_counts: dict[str, int] = {}
    queue_backlog: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    completed_1h = 0
    completed_24h = 0
    durations: list[float] = []

    for r in runs:
        s = r.status.value
        status_counts[s] = status_counts.get(s, 0) + 1
        if r.status in {RunStatus.PENDING, RunStatus.QUEUED, RunStatus.RETRYING}:
            bucket = (
                "critical"
                if r.priority >= 9
                else "high"
                if r.priority >= 7
                else "medium"
                if r.priority >= 4
                else "low"
            )
            queue_backlog[bucket] += 1
        if r.status in {RunStatus.COMPLETED, RunStatus.SUCCEEDED} and r.completed_at is not None:
            comp = (
                r.completed_at.astimezone(UTC)
                if r.completed_at.tzinfo
                else r.completed_at.replace(tzinfo=UTC)
            )
            if comp >= one_hour_ago:
                completed_1h += 1
            if comp >= one_day_ago:
                completed_24h += 1
        if r.duration_ms is not None and r.duration_ms >= 0:
            durations.append(float(r.duration_ms))

    completed_total = status_counts.get("completed", 0) + status_counts.get("succeeded", 0)
    failed_total = status_counts.get("failed", 0) + status_counts.get("timed_out", 0)
    terminal_total = completed_total + failed_total
    success_rate = round((completed_total / terminal_total) * 100.0, 2) if terminal_total else 0.0
    failure_rate = round((failed_total / terminal_total) * 100.0, 2) if terminal_total else 0.0
    avg_duration_ms = round(sum(durations) / len(durations), 2) if durations else 0.0

    # Outbox backlog
    outbox_pending = int(
        db.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.status == OutboxStatus.PENDING)
        )
        or 0
    )

    # Worker health
    workers = list(db.scalars(select(Worker)).all())
    worker_counts = {
        "total": len(workers),
        "online": sum(1 for w in workers if w.status == WorkerStatus.ONLINE),
        "idle": sum(1 for w in workers if w.status == WorkerStatus.IDLE),
        "busy": sum(1 for w in workers if w.status == WorkerStatus.BUSY),
        "offline": sum(1 for w in workers if w.status == WorkerStatus.OFFLINE),
        "draining": sum(1 for w in workers if w.status == WorkerStatus.DRAINING),
    }

    # DLQ & recovery stats
    dlq_stmt = (
        select(func.count())
        .select_from(DeadLetterJob)
        .where(DeadLetterJob.status == DeadLetterStatus.UNRESOLVED)
    )
    if job_filter is not None:
        dlq_stmt = dlq_stmt.join(Job, DeadLetterJob.job_id == Job.id).where(job_filter)
    dlq_unresolved = int(db.scalar(dlq_stmt) or 0)

    recovery_stmt = select(RecoveryEvent.event_type, func.count()).group_by(
        RecoveryEvent.event_type
    )
    if job_filter is not None:
        owned_runs = select(JobRun.id).join(Job, JobRun.job_id == Job.id).where(job_filter)
        recovery_stmt = recovery_stmt.where(RecoveryEvent.job_run_id.in_(owned_runs))
    recovery_by_type = {str(k): int(v) for k, v in db.execute(recovery_stmt).all()}

    return {
        "timestamp": now.isoformat(),
        "total_jobs": total_jobs,
        "total_runs": len(runs),
        "status_counts": status_counts,
        "running_runs": status_counts.get("running", 0),
        "completed_runs": completed_total,
        "failed_runs": failed_total,
        "retrying_runs": status_counts.get("retrying", 0),
        "pending_runs": status_counts.get("pending", 0),
        "queued_runs": status_counts.get("queued", 0),
        "cancelled_runs": status_counts.get("cancelled", 0),
        "success_rate_pct": success_rate,
        "failure_rate_pct": failure_rate,
        "avg_duration_ms": avg_duration_ms,
        "throughput": {
            "completed_last_1h": completed_1h,
            "completed_last_24h": completed_24h,
            "runs_per_minute_1h": round(completed_1h / 60.0, 2),
        },
        "queue_backlog": {
            "total": sum(queue_backlog.values()),
            "outbox_pending": outbox_pending,
            "by_priority": queue_backlog,
        },
        "workers": worker_counts,
        "recovery": {
            "dead_letter_unresolved": dlq_unresolved,
            "total_events": sum(recovery_by_type.values()),
            "by_type": recovery_by_type,
        },
    }


def render_prometheus_metrics(db: Session) -> tuple[bytes, str]:
    """Generate Prometheus text format from HTTP histograms + live DB snapshot."""
    summary = compute_metrics_summary(db, current_user=None)
    snap_registry = CollectorRegistry()

    g_jobs = Gauge("jobflow_jobs_total", "Total registered jobs.", registry=snap_registry)
    g_jobs.set(summary["total_jobs"])

    g_runs_status = Gauge(
        "jobflow_job_runs_by_status",
        "Current count of job runs grouped by lifecycle status.",
        ["status"],
        registry=snap_registry,
    )
    for st in (
        "pending",
        "queued",
        "running",
        "retrying",
        "completed",
        "succeeded",
        "failed",
        "timed_out",
        "cancelled",
    ):
        g_runs_status.labels(status=st).set(summary["status_counts"].get(st, 0))

    g_backlog = Gauge(
        "jobflow_queue_backlog",
        "Pending, queued, and retrying job runs by priority queue.",
        ["queue"],
        registry=snap_registry,
    )
    for q_name, q_count in summary["queue_backlog"]["by_priority"].items():
        g_backlog.labels(queue=q_name).set(q_count)

    g_outbox = Gauge(
        "jobflow_outbox_pending",
        "Pending transactional outbox events awaiting broker publish.",
        registry=snap_registry,
    )
    g_outbox.set(summary["queue_backlog"]["outbox_pending"])

    g_workers = Gauge(
        "jobflow_worker_count",
        "Registered distributed workers grouped by operational status.",
        ["status"],
        registry=snap_registry,
    )
    for w_status, w_count in summary["workers"].items():
        if w_status != "total":
            g_workers.labels(status=w_status).set(w_count)

    g_success_rate = Gauge(
        "jobflow_runs_success_rate_percent",
        "Percentage of terminal job runs that succeeded.",
        registry=snap_registry,
    )
    g_success_rate.set(summary["success_rate_pct"])

    g_failure_rate = Gauge(
        "jobflow_runs_failure_rate_percent",
        "Percentage of terminal job runs that failed or timed out.",
        registry=snap_registry,
    )
    g_failure_rate.set(summary["failure_rate_pct"])

    g_avg_dur = Gauge(
        "jobflow_run_avg_duration_ms",
        "Average recorded job run duration in milliseconds.",
        registry=snap_registry,
    )
    g_avg_dur.set(summary["avg_duration_ms"])

    g_throughput = Gauge(
        "jobflow_throughput_completed_last_1h",
        "Job runs completed within the trailing 60 minutes.",
        registry=snap_registry,
    )
    g_throughput.set(summary["throughput"]["completed_last_1h"])

    g_dlq = Gauge(
        "jobflow_dead_letter_unresolved",
        "Unresolved dead-lettered job runs awaiting review or manual retry.",
        registry=snap_registry,
    )
    g_dlq.set(summary["recovery"]["dead_letter_unresolved"])

    g_rec = Gauge(
        "jobflow_recovery_events_total",
        "Recorded recovery and retry events grouped by event type.",
        ["event_type"],
        registry=snap_registry,
    )
    for ev_type, ev_count in summary["recovery"]["by_type"].items():
        g_rec.labels(event_type=ev_type).set(ev_count)

    combined = generate_latest(HTTP_REGISTRY) + generate_latest(snap_registry)
    return combined, CONTENT_TYPE_LATEST
