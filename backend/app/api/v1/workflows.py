"""REST API endpoints for DAG workflow creation, visualization, execution, and deletion."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_audit_service,
    get_client_context,
    get_current_user,
    require_roles,
)
from app.core.constants import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.db.session import get_db
from app.models.enums import AuditStatus, UserRole, WorkflowNodeRunStatus
from app.models.job import Job
from app.models.user import User
from app.models.workflow import (
    Workflow,
    WorkflowDependency,
    WorkflowNode,
    WorkflowNodeRun,
    WorkflowRun,
)
from app.scheduler.cron import compute_next_cron_run
from app.schemas.common import ErrorResponse, PaginationMeta
from app.schemas.workflow import (
    ReactFlowEdge,
    ReactFlowGraph,
    ReactFlowNode,
    ReactFlowPosition,
    TriggerWorkflowRequest,
    WorkflowCreate,
    WorkflowDetailResponse,
    WorkflowListResponse,
    WorkflowNodeRunResponse,
    WorkflowRunDetailResponse,
    WorkflowRunListResponse,
    WorkflowRunSummaryResponse,
    WorkflowSummaryResponse,
)
from app.services.audit_service import AuditService, ClientContext
from app.workflows.dag import InvalidDAGError, compute_auto_layout, validate_and_sort_dag
from app.workflows.orchestrator import start_workflow_run

router = APIRouter(tags=["Workflows"])


def _build_react_flow_graph(
    nodes: list[WorkflowNode],
    deps: list[WorkflowDependency],
    node_status_by_id: dict[uuid.UUID, WorkflowNodeRunStatus] | None = None,
) -> ReactFlowGraph:
    id_to_node = {n.id: n for n in nodes}
    rf_nodes: list[ReactFlowNode] = []
    for node in sorted(nodes, key=lambda n: (n.position_x, n.position_y, n.node_key)):
        data: dict[str, object] = {
            "label": node.label,
            "node_key": node.node_key,
            "job_id": str(node.job_id),
        }
        if node_status_by_id is not None and node.id in node_status_by_id:
            data["status"] = node_status_by_id[node.id].value
        rf_nodes.append(
            ReactFlowNode(
                id=node.node_key,
                type="jobNode",
                position=ReactFlowPosition(x=node.position_x, y=node.position_y),
                data=data,
            )
        )

    rf_edges: list[ReactFlowEdge] = []
    for dep in deps:
        parent = id_to_node.get(dep.parent_node_id)
        child = id_to_node.get(dep.child_node_id)
        if parent is None or child is None:
            continue
        is_active = bool(
            node_status_by_id is not None
            and node_status_by_id.get(parent.id) == WorkflowNodeRunStatus.RUNNING
        )
        rf_edges.append(
            ReactFlowEdge(
                id=f"{parent.node_key}->{child.node_key}",
                source=parent.node_key,
                target=child.node_key,
                animated=is_active,
            )
        )

    return ReactFlowGraph(nodes=rf_nodes, edges=rf_edges)


def _get_workflow_or_404(db: Session, workflow_id: uuid.UUID) -> Workflow:
    wf = db.get(Workflow, workflow_id)
    if wf is None:
        raise NotFoundError("Workflow", workflow_id)
    return wf


def _ensure_workflow_read(wf: Workflow, user: User) -> None:
    if user.role == UserRole.ADMIN or wf.owner_id == user.id:
        return
    raise ForbiddenError("You do not have permission to access this workflow.")


def _ensure_workflow_manage(wf: Workflow, user: User) -> None:
    if user.role == UserRole.ADMIN:
        return
    if user.role == UserRole.DEVELOPER and wf.owner_id == user.id:
        return
    raise ForbiddenError("You do not have permission to manage this workflow.")


@router.post(
    "/workflows",
    response_model=WorkflowDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and validate a DAG workflow",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)
def create_workflow(
    payload: WorkflowCreate,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> WorkflowDetailResponse:
    """Validate nodes/edges as a non-empty DAG and persist the workflow definition."""
    node_keys = [n.node_key for n in payload.nodes]
    edges = [(d.parent_node_key, d.child_node_key) for d in payload.dependencies]

    try:
        topo_order, levels = validate_and_sort_dag(node_keys, edges)
    except InvalidDAGError as exc:
        raise ValidationAppError(str(exc)) from exc

    dup = db.scalar(
        select(Workflow).where(Workflow.owner_id == current_user.id, Workflow.name == payload.name)
    )
    if dup is not None:
        raise ConflictError(f"You already have a workflow named '{payload.name}'.")

    # Verify all referenced jobs exist and belong to the caller (unless admin).
    for node_in in payload.nodes:
        job = db.get(Job, node_in.job_id)
        if job is None:
            raise NotFoundError("Job", node_in.job_id)
        if current_user.role != UserRole.ADMIN and job.owner_id != current_user.id:
            raise ForbiddenError(f"You do not own job '{node_in.job_id}'.")

    next_run_at = None
    if payload.cron_expression and payload.is_active:
        next_run_at = compute_next_cron_run(
            payload.cron_expression,
            payload.timezone,
            datetime.now(UTC),
        )

    wf = Workflow(
        owner_id=current_user.id,
        name=payload.name,
        description=payload.description,
        is_active=payload.is_active,
        priority=payload.priority,
        cron_expression=payload.cron_expression,
        timezone=payload.timezone,
        next_run_at=next_run_at,
    )
    db.add(wf)
    db.flush()

    auto_pos = compute_auto_layout(levels)
    created_nodes: dict[str, WorkflowNode] = {}
    for node_in in payload.nodes:
        px, py = auto_pos.get(node_in.node_key, (0.0, 0.0))
        node = WorkflowNode(
            workflow_id=wf.id,
            job_id=node_in.job_id,
            node_key=node_in.node_key,
            label=node_in.label or node_in.node_key,
            position_x=node_in.position_x if node_in.position_x is not None else px,
            position_y=node_in.position_y if node_in.position_y is not None else py,
            priority=node_in.priority,
        )
        db.add(node)
        created_nodes[node.node_key] = node
    db.flush()

    created_deps: list[WorkflowDependency] = []
    for dep_in in payload.dependencies:
        dep = WorkflowDependency(
            workflow_id=wf.id,
            parent_node_id=created_nodes[dep_in.parent_node_key].id,
            child_node_id=created_nodes[dep_in.child_node_key].id,
        )
        db.add(dep)
        created_deps.append(dep)

    db.commit()
    db.refresh(wf)

    audit_service.record(
        action="workflow.created",
        resource_type="workflow",
        resource_id=wf.id,
        actor_user_id=current_user.id,
        status=AuditStatus.SUCCESS,
        client_context=client_context,
        details={"node_count": len(created_nodes), "edge_count": len(created_deps)},
    )

    summary = WorkflowSummaryResponse.model_validate(wf)
    return WorkflowDetailResponse(
        **summary.model_dump(),
        topological_order=topo_order,
        execution_levels=levels,
        graph=_build_react_flow_graph(list(created_nodes.values()), created_deps),
    )


@router.get(
    "/workflows",
    response_model=WorkflowListResponse,
    summary="List authorized workflows",
)
def list_workflows(
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowListResponse:
    stmt = select(Workflow)
    count_stmt = select(func.count()).select_from(Workflow)
    if current_user.role != UserRole.ADMIN:
        stmt = stmt.where(Workflow.owner_id == current_user.id)
        count_stmt = count_stmt.where(Workflow.owner_id == current_user.id)

    total = db.scalar(count_stmt) or 0
    items = list(
        db.scalars(stmt.order_by(Workflow.created_at.desc()).limit(limit).offset(offset)).all()
    )
    return WorkflowListResponse(
        items=[WorkflowSummaryResponse.model_validate(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/workflows/{workflow_id}",
    response_model=WorkflowDetailResponse,
    summary="Get a workflow and its React Flow DAG graph",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def get_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    wf = _get_workflow_or_404(db, workflow_id)
    _ensure_workflow_read(wf, current_user)

    nodes = list(db.scalars(select(WorkflowNode).where(WorkflowNode.workflow_id == wf.id)).all())
    deps = list(
        db.scalars(select(WorkflowDependency).where(WorkflowDependency.workflow_id == wf.id)).all()
    )
    id_to_key = {n.id: n.node_key for n in nodes}
    edges = [(id_to_key[d.parent_node_id], id_to_key[d.child_node_id]) for d in deps]
    topo_order, levels = validate_and_sort_dag([n.node_key for n in nodes], edges)

    summary = WorkflowSummaryResponse.model_validate(wf)
    return WorkflowDetailResponse(
        **summary.model_dump(),
        topological_order=topo_order,
        execution_levels=levels,
        graph=_build_react_flow_graph(nodes, deps),
    )


@router.delete(
    "/workflows/{workflow_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a workflow",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
    },
)
def delete_workflow(
    workflow_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> Response:
    wf = _get_workflow_or_404(db, workflow_id)
    _ensure_workflow_manage(wf, current_user)
    db.delete(wf)
    db.commit()
    audit_service.record(
        action="workflow.deleted",
        resource_type="workflow",
        resource_id=workflow_id,
        actor_user_id=current_user.id,
        status=AuditStatus.SUCCESS,
        client_context=client_context,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/workflows/{workflow_id}/run",
    response_model=WorkflowRunDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Trigger manual execution of a workflow",
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
def trigger_workflow(
    workflow_id: uuid.UUID,
    payload: TriggerWorkflowRequest | None = None,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.DEVELOPER)),
    db: Session = Depends(get_db),
    audit_service: AuditService = Depends(get_audit_service),
    client_context: ClientContext = Depends(get_client_context),
) -> WorkflowRunDetailResponse:
    wf = _get_workflow_or_404(db, workflow_id)
    _ensure_workflow_manage(wf, current_user)

    req = payload or TriggerWorkflowRequest()
    key = req.idempotency_key or f"wf-manual:{wf.id}:{uuid.uuid4()}"
    wf_run, _ = start_workflow_run(
        db,
        workflow=wf,
        trigger_type="manual",
        occurrence_id=key,
        idempotency_key=key,
    )

    audit_service.record(
        action="workflow.triggered",
        resource_type="workflow_run",
        resource_id=wf_run.id,
        actor_user_id=current_user.id,
        status=AuditStatus.SUCCESS,
        client_context=client_context,
        details={"workflow_id": str(wf.id)},
    )
    return _build_run_detail(db, wf_run)


@router.get(
    "/workflows/{workflow_id}/runs",
    response_model=WorkflowRunListResponse,
    summary="List execution runs for a workflow",
)
def list_workflow_runs(
    workflow_id: uuid.UUID,
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowRunListResponse:
    wf = _get_workflow_or_404(db, workflow_id)
    _ensure_workflow_read(wf, current_user)

    count_stmt = (
        select(func.count()).select_from(WorkflowRun).where(WorkflowRun.workflow_id == wf.id)
    )
    total = db.scalar(count_stmt) or 0
    runs = list(
        db.scalars(
            select(WorkflowRun)
            .where(WorkflowRun.workflow_id == wf.id)
            .order_by(WorkflowRun.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return WorkflowRunListResponse(
        items=[WorkflowRunSummaryResponse.model_validate(r) for r in runs],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/workflow-runs/{run_id}",
    response_model=WorkflowRunDetailResponse,
    summary="Get a workflow run with per-node status and React Flow graph",
)
def get_workflow_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowRunDetailResponse:
    wf_run = db.get(WorkflowRun, run_id)
    if wf_run is None:
        raise NotFoundError("WorkflowRun", run_id)
    wf = _get_workflow_or_404(db, wf_run.workflow_id)
    _ensure_workflow_read(wf, current_user)
    return _build_run_detail(db, wf_run)


def _build_run_detail(db: Session, wf_run: WorkflowRun) -> WorkflowRunDetailResponse:
    nodes = list(
        db.scalars(select(WorkflowNode).where(WorkflowNode.workflow_id == wf_run.workflow_id)).all()
    )
    deps = list(
        db.scalars(
            select(WorkflowDependency).where(WorkflowDependency.workflow_id == wf_run.workflow_id)
        ).all()
    )
    node_runs = list(
        db.scalars(
            select(WorkflowNodeRun).where(WorkflowNodeRun.workflow_run_id == wf_run.id)
        ).all()
    )
    id_to_key = {n.id: n.node_key for n in nodes}
    status_by_node_id = {nr.workflow_node_id: nr.status for nr in node_runs}

    summary = WorkflowRunSummaryResponse.model_validate(wf_run)
    serialized_node_runs = [
        WorkflowNodeRunResponse(
            id=nr.id,
            workflow_node_id=nr.workflow_node_id,
            node_key=id_to_node_key(id_to_key, nr.workflow_node_id),
            job_id=nr.job_id,
            job_run_id=nr.job_run_id,
            status=nr.status,
            dispatch_key=nr.dispatch_key,
            started_at=nr.started_at,
            completed_at=nr.completed_at,
            error_message=nr.error_message,
        )
        for nr in sorted(node_runs, key=lambda r: id_to_node_key(id_to_key, r.workflow_node_id))
    ]
    return WorkflowRunDetailResponse(
        **summary.model_dump(),
        node_runs=serialized_node_runs,
        graph=_build_react_flow_graph(nodes, deps, node_status_by_id=status_by_node_id),
    )


def id_to_node_key(mapping: dict[uuid.UUID, str], node_id: uuid.UUID) -> str:
    return mapping.get(node_id, str(node_id))
