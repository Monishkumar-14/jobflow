"""DAG workflow orchestration: triggering runs, parallel dispatch, and failure propagation."""

import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import ConflictError, ValidationAppError
from app.models.enums import (
    RunStatus,
    WorkflowNodeRunStatus,
    WorkflowRunStatus,
)
from app.models.job import Job
from app.models.job_run import JobRun
from app.models.workflow import (
    Workflow,
    WorkflowDependency,
    WorkflowNode,
    WorkflowNodeRun,
    WorkflowRun,
)
from app.scheduler.cron import InvalidCronError, InvalidTimezoneError, compute_next_cron_run
from app.workers.dispatcher import enqueue_outbox_event
from app.workflows.dag import InvalidDAGError, validate_and_sort_dag

logger = logging.getLogger(__name__)

_FAILURE_PARENT_STATUSES = frozenset(
    {
        WorkflowNodeRunStatus.FAILED,
        WorkflowNodeRunStatus.BLOCKED,
        WorkflowNodeRunStatus.SKIPPED,
        WorkflowNodeRunStatus.CANCELLED,
    }
)
_ACTIVE_NODE_STATUSES = frozenset(
    {
        WorkflowNodeRunStatus.PENDING,
        WorkflowNodeRunStatus.QUEUED,
        WorkflowNodeRunStatus.RUNNING,
    }
)


def start_workflow_run(
    db: Session,
    *,
    workflow: Workflow,
    trigger_type: str = "manual",
    occurrence_id: str | None = None,
    idempotency_key: str | None = None,
    scheduled_for: datetime | None = None,
    commit: bool = True,
) -> tuple[WorkflowRun, list[uuid.UUID]]:
    """Create a WorkflowRun and all WorkflowNodeRuns, then dispatch root nodes.

    Returns (workflow_run, newly_created_job_run_ids).
    """
    nodes = list(
        db.scalars(select(WorkflowNode).where(WorkflowNode.workflow_id == workflow.id)).all()
    )
    if not nodes:
        raise ValidationAppError("Cannot execute an empty workflow with no nodes.")

    deps = list(
        db.scalars(
            select(WorkflowDependency).where(WorkflowDependency.workflow_id == workflow.id)
        ).all()
    )
    node_id_to_key = {n.id: n.node_key for n in nodes}
    edges = [(node_id_to_key[d.parent_node_id], node_id_to_key[d.child_node_id]) for d in deps]
    try:
        validate_and_sort_dag([n.node_key for n in nodes], edges)
    except InvalidDAGError as exc:
        raise ValidationAppError(str(exc)) from exc

    if idempotency_key is not None:
        existing = db.scalar(
            select(WorkflowRun).where(WorkflowRun.idempotency_key == idempotency_key)
        )
        if existing is not None:
            raise ConflictError(
                f"A workflow run with idempotency_key '{idempotency_key}' already exists."
            )

    now = datetime.now(UTC)
    wf_run = WorkflowRun(
        workflow_id=workflow.id,
        trigger_type=trigger_type,
        status=WorkflowRunStatus.RUNNING,
        occurrence_id=occurrence_id,
        idempotency_key=idempotency_key,
        scheduled_for=scheduled_for,
        started_at=now,
    )
    db.add(wf_run)
    db.flush()

    for node in nodes:
        db.add(
            WorkflowNodeRun(
                workflow_run_id=wf_run.id,
                workflow_node_id=node.id,
                job_id=node.job_id,
                status=WorkflowNodeRunStatus.PENDING,
            )
        )
    db.flush()

    dispatched_job_run_ids = advance_workflow_run(db, workflow_run_id=wf_run.id, now=now)
    if commit:
        db.commit()
        db.refresh(wf_run)
    else:
        db.flush()
    return wf_run, dispatched_job_run_ids


def advance_workflow_run(
    db: Session,
    *,
    workflow_run_id: uuid.UUID,
    now: datetime | None = None,
) -> list[uuid.UUID]:
    """Advance a WorkflowRun: dispatch ready nodes in parallel and block downstream failures."""
    ts = now or datetime.now(UTC)
    wf_run = db.get(WorkflowRun, workflow_run_id)
    if wf_run is None or wf_run.status in {
        WorkflowRunStatus.COMPLETED,
        WorkflowRunStatus.FAILED,
        WorkflowRunStatus.CANCELLED,
    }:
        return []

    deps = list(
        db.scalars(
            select(WorkflowDependency).where(WorkflowDependency.workflow_id == wf_run.workflow_id)
        ).all()
    )
    parents_by_node: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for dep in deps:
        parents_by_node[dep.child_node_id].append(dep.parent_node_id)

    node_runs = list(
        db.scalars(
            select(WorkflowNodeRun).where(WorkflowNodeRun.workflow_run_id == workflow_run_id)
        ).all()
    )
    nodes_by_node_id = {nr.workflow_node_id: nr for nr in node_runs}
    wf_nodes = {
        n.id: n
        for n in db.scalars(
            select(WorkflowNode).where(WorkflowNode.workflow_id == wf_run.workflow_id)
        ).all()
    }

    # 1. Propagate BLOCKED transitively from any failed/blocked/cancelled/skipped parent.
    changed = True
    while changed:
        changed = False
        for nr in node_runs:
            if nr.status != WorkflowNodeRunStatus.PENDING:
                continue
            parent_ids = parents_by_node.get(nr.workflow_node_id, [])
            failed_parents = [
                pid
                for pid in parent_ids
                if nodes_by_node_id[pid].status in _FAILURE_PARENT_STATUSES
            ]
            if failed_parents:
                nr.status = WorkflowNodeRunStatus.BLOCKED
                nr.completed_at = ts
                nr.error_message = "Blocked because one or more parent nodes did not succeed."
                changed = True

    # 2. Atomically dispatch every PENDING node whose parents are ALL COMPLETED.
    dispatched_job_run_ids: list[uuid.UUID] = []
    for nr in node_runs:
        if nr.status != WorkflowNodeRunStatus.PENDING:
            continue
        parent_ids = parents_by_node.get(nr.workflow_node_id, [])
        all_parents_done = all(
            nodes_by_node_id[pid].status == WorkflowNodeRunStatus.COMPLETED for pid in parent_ids
        )
        if not all_parents_done:
            continue

        dispatch_key = f"wfnr:{wf_run.id}:{nr.workflow_node_id}"
        # Conditional CAS prevents duplicate node dispatch across concurrent workers!
        cas = (
            update(WorkflowNodeRun)
            .where(
                WorkflowNodeRun.id == nr.id,
                WorkflowNodeRun.status == WorkflowNodeRunStatus.PENDING,
            )
            .values(
                status=WorkflowNodeRunStatus.QUEUED,
                dispatch_key=dispatch_key,
                updated_at=ts,
            )
        )
        res = db.execute(cas)
        if (res.rowcount or 0) == 0:
            continue

        wf_node = wf_nodes.get(nr.workflow_node_id)
        job = db.get(Job, nr.job_id)
        priority = (
            wf_node.priority
            if wf_node is not None and wf_node.priority is not None
            else (job.priority if job is not None else 5)
        )
        job_run = JobRun(
            job_id=nr.job_id,
            status=RunStatus.PENDING,
            attempt=1,
            priority=priority,
            occurrence_id=dispatch_key,
            idempotency_key=dispatch_key,
            scheduled_for=ts,
        )
        try:
            with db.begin_nested():
                db.add(job_run)
                db.flush()
                enqueue_outbox_event(db, job_run=job_run)
                db.flush()
            nr.job_run_id = job_run.id
            nr.status = WorkflowNodeRunStatus.QUEUED
            dispatched_job_run_ids.append(job_run.id)
        except IntegrityError:
            logger.info(
                "Skipped duplicate workflow node dispatch",
                extra={"dispatch_key": dispatch_key},
            )

    # 3. Recompute overall WorkflowRun terminal status.
    db.flush()
    statuses = [nr.status for nr in node_runs]
    if all(s == WorkflowNodeRunStatus.COMPLETED for s in statuses):
        wf_run.status = WorkflowRunStatus.COMPLETED
        wf_run.completed_at = ts
    elif not any(s in _ACTIVE_NODE_STATUSES for s in statuses) and any(
        s in _FAILURE_PARENT_STATUSES for s in statuses
    ):
        wf_run.status = WorkflowRunStatus.FAILED
        wf_run.completed_at = ts
    else:
        wf_run.status = WorkflowRunStatus.RUNNING

    db.add(wf_run)
    return dispatched_job_run_ids


def sync_node_run_from_job_run(
    session_factory: sessionmaker[Session],
    *,
    job_run_id: uuid.UUID,
) -> list[uuid.UUID]:
    """Update WorkflowNodeRun after its JobRun finishes and advance the parent DAG."""
    now = datetime.now(UTC)
    with session_factory() as db:
        nr = db.scalar(select(WorkflowNodeRun).where(WorkflowNodeRun.job_run_id == job_run_id))
        if nr is None:
            return []
        job_run = db.get(JobRun, job_run_id)
        if job_run is None:
            return []

        if job_run.status in {RunStatus.COMPLETED, RunStatus.SUCCEEDED}:
            nr.status = WorkflowNodeRunStatus.COMPLETED
        elif job_run.status == RunStatus.CANCELLED:
            nr.status = WorkflowNodeRunStatus.CANCELLED
        elif job_run.status in {RunStatus.FAILED, RunStatus.TIMED_OUT}:
            nr.status = WorkflowNodeRunStatus.FAILED
        elif job_run.status == RunStatus.RUNNING:
            nr.status = WorkflowNodeRunStatus.RUNNING
            nr.started_at = job_run.started_at or now
            db.commit()
            return []
        else:
            return []

        nr.started_at = nr.started_at or job_run.started_at
        nr.completed_at = job_run.completed_at or now
        nr.error_message = job_run.error_message
        db.add(nr)
        db.flush()

        dispatched = advance_workflow_run(db, workflow_run_id=nr.workflow_run_id, now=now)
        db.commit()
        return dispatched


def poll_due_workflows(db: Session, *, tick_now: datetime, batch_size: int = 25) -> int:
    """Trigger scheduled cron workflows due at or before tick_now (called by SchedulerEngine)."""
    stmt = (
        select(Workflow)
        .where(
            Workflow.is_active.is_(True),
            Workflow.cron_expression.is_not(None),
            Workflow.next_run_at.is_not(None),
            Workflow.next_run_at <= tick_now,
        )
        .order_by(Workflow.priority.desc(), Workflow.next_run_at.asc())
        .limit(batch_size)
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    due_workflows = list(db.scalars(stmt).all())
    triggered = 0

    for wf in due_workflows:
        if wf.next_run_at is None or wf.cron_expression is None:
            continue
        due_utc = (
            wf.next_run_at.astimezone(UTC)
            if wf.next_run_at.tzinfo
            else wf.next_run_at.replace(tzinfo=UTC)
        )
        occurrence_id = f"wf:{wf.id}:{due_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        try:
            next_run = compute_next_cron_run(wf.cron_expression, wf.timezone, tick_now)
        except (InvalidCronError, InvalidTimezoneError) as exc:
            wf.is_active = False
            wf.last_error = str(exc)
            db.add(wf)
            continue

        # Atomic CAS guard against duplicate triggers across concurrent schedulers.
        cas = (
            update(Workflow)
            .where(
                Workflow.id == wf.id,
                Workflow.is_active.is_(True),
                Workflow.next_run_at == wf.next_run_at,
            )
            .values(
                next_run_at=next_run,
                last_run_at=tick_now,
                last_error=None,
                updated_at=tick_now,
            )
        )
        res = db.execute(cas)
        if (res.rowcount or 0) == 0:
            continue

        existing_run = db.scalar(
            select(WorkflowRun).where(WorkflowRun.occurrence_id == occurrence_id)
        )
        if existing_run is not None:
            continue

        try:
            with db.begin_nested():
                start_workflow_run(
                    db,
                    workflow=wf,
                    trigger_type="scheduled",
                    occurrence_id=occurrence_id,
                    idempotency_key=occurrence_id,
                    scheduled_for=due_utc,
                    commit=False,
                )
            triggered += 1
        except (ValidationAppError, ConflictError, IntegrityError) as exc:
            logger.warning(
                "Scheduled workflow run skipped",
                extra={"workflow_id": str(wf.id), "error": str(exc)},
            )

    return triggered
