"""Authenticated Server-Sent Events (SSE) for real-time telemetry and live log tailing."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies import get_audit_service, get_client_context, get_current_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.enums import RunStatus
from app.models.execution_log import ExecutionLog
from app.models.job_run import JobRun
from app.models.user import User
from app.monitoring.metrics import compute_metrics_summary
from app.repositories.job_repository import JobRepository
from app.repositories.job_run_repository import JobRunRepository
from app.repositories.schedule_repository import ScheduleRepository
from app.services.audit_service import AuditService, ClientContext
from app.services.schedule_service import ScheduleService

router = APIRouter(prefix="/stream", tags=["Real-Time Stream"])

_TERMINAL_RUN_STATUSES = frozenset(
    {
        RunStatus.COMPLETED,
        RunStatus.SUCCEEDED,
        RunStatus.FAILED,
        RunStatus.TIMED_OUT,
        RunStatus.CANCELLED,
    }
)


def _format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.get(
    "/events",
    summary="SSE stream of live metrics and cluster health snapshots",
)
async def stream_events(
    max_events: int | None = Query(default=None, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Stream RBAC-scoped metrics updates over Server-Sent Events."""
    interval = settings.sse_poll_interval_seconds
    session_factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    user_snapshot = User(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        password_hash="",
        role=current_user.role,
        is_active=current_user.is_active,
    )

    async def _event_generator() -> AsyncIterator[str]:
        sent = 0
        yield _format_sse("connected", {"timestamp": datetime.now(UTC).isoformat()})
        while True:
            with session_factory() as poll_db:
                summary = compute_metrics_summary(poll_db, current_user=user_snapshot)
            yield _format_sse("metrics", summary)
            sent += 1
            if max_events is not None and sent >= max_events:
                break
            await asyncio.sleep(interval)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/job-runs/{run_id}/logs",
    summary="SSE live tail stream of execution logs for an authorized job run",
)
async def stream_job_run_logs(
    run_id: uuid.UUID,
    max_events: int | None = Query(default=None, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Stream new execution logs and status transitions for one JobRun until completion."""
    # Enforce RBAC read authorization before opening the live stream.
    svc = ScheduleService(
        ScheduleRepository(db),
        JobRepository(db),
        JobRunRepository(db),
        audit_service,
    )
    svc.get_job_run(run_id, current_user=current_user, client_context=client_context)
    interval = max(0.5, min(settings.sse_poll_interval_seconds, 5.0))
    session_factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)

    async def _log_generator() -> AsyncIterator[str]:
        seen_ids: set[uuid.UUID] = set()
        emitted = 0
        last_status: str | None = None

        while True:
            with session_factory() as poll_db:
                run = poll_db.get(JobRun, run_id)
                if run is None:
                    yield _format_sse("done", {"status": "missing"})
                    break

                logs = list(
                    poll_db.scalars(
                        select(ExecutionLog)
                        .where(ExecutionLog.job_run_id == run_id)
                        .order_by(ExecutionLog.created_at.asc())
                    ).all()
                )
                for entry in logs:
                    if entry.id in seen_ids:
                        continue
                    seen_ids.add(entry.id)
                    yield _format_sse(
                        "log",
                        {
                            "id": str(entry.id),
                            "job_run_id": str(entry.job_run_id),
                            "level": entry.level.value,
                            "message": entry.message,
                            "metadata_json": entry.metadata_json,
                            "created_at": entry.created_at.isoformat(),
                        },
                    )
                    emitted += 1
                    if max_events is not None and emitted >= max_events:
                        return

                cur_status = run.status.value
                if cur_status != last_status:
                    last_status = cur_status
                    yield _format_sse(
                        "status",
                        {
                            "status": cur_status,
                            "duration_ms": run.duration_ms,
                            "error_message": run.error_message,
                        },
                    )
                    emitted += 1
                    if max_events is not None and emitted >= max_events:
                        return

                if run.status in _TERMINAL_RUN_STATUSES:
                    yield _format_sse("done", {"status": cur_status})
                    break

            await asyncio.sleep(interval)

    return StreamingResponse(
        _log_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
