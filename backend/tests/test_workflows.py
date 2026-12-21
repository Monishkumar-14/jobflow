"""Unit and integration tests for Phase 5 DAG Workflow Engine."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    JobType,
    Workflow,
    WorkflowNodeRunStatus,
    WorkflowRun,
    WorkflowRunStatus,
)
from app.scheduler.engine import SchedulerEngine
from app.workers.executor import execute_job_run
from app.workflows.orchestrator import advance_workflow_run


def _sf(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def _create_job(
    client: TestClient,
    headers: dict[str, str],
    name: str,
    job_type: str = JobType.SAMPLE_REPORT.value,
    payload: dict | None = None,
) -> str:
    resp = client.post(
        "/api/v1/jobs",
        json={"name": name, "job_type": job_type, "payload": payload or {}},
        headers=headers,
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_empty_workflow_rejected(client: TestClient, dev_headers: dict[str, str]) -> None:
    resp = client.post(
        "/api/v1/workflows",
        json={"name": "empty-dag", "nodes": [], "dependencies": []},
        headers=dev_headers,
    )
    assert resp.status_code == 422
    assert "at least one node" in resp.json()["error"]["message"].lower()


def test_circular_dependency_and_self_loop_rejected(
    client: TestClient,
    dev_headers: dict[str, str],
) -> None:
    j_a = _create_job(client, dev_headers, "cyc-a")
    j_b = _create_job(client, dev_headers, "cyc-b")
    j_c = _create_job(client, dev_headers, "cyc-c")

    # 3-node cycle: A -> B -> C -> A
    cycle_resp = client.post(
        "/api/v1/workflows",
        json={
            "name": "cycle-dag",
            "nodes": [
                {"node_key": "a", "job_id": j_a},
                {"node_key": "b", "job_id": j_b},
                {"node_key": "c", "job_id": j_c},
            ],
            "dependencies": [
                {"parent_node_key": "a", "child_node_key": "b"},
                {"parent_node_key": "b", "child_node_key": "c"},
                {"parent_node_key": "c", "child_node_key": "a"},
            ],
        },
        headers=dev_headers,
    )
    assert cycle_resp.status_code == 422
    assert "circular dependency" in cycle_resp.json()["error"]["message"].lower()

    # Self-loop: A -> A
    self_loop = client.post(
        "/api/v1/workflows",
        json={
            "name": "self-loop-dag",
            "nodes": [{"node_key": "a", "job_id": j_a}],
            "dependencies": [{"parent_node_key": "a", "child_node_key": "a"}],
        },
        headers=dev_headers,
    )
    assert self_loop.status_code == 422
    assert "self-loop" in self_loop.json()["error"]["message"].lower()


def test_linear_workflow_executes_sequentially_and_returns_react_flow_graph(
    client: TestClient,
    db_engine: Engine,
    dev_headers: dict[str, str],
) -> None:
    sf = _sf(db_engine)
    j1 = _create_job(client, dev_headers, "lin-extract")
    j2 = _create_job(client, dev_headers, "lin-transform")
    j3 = _create_job(client, dev_headers, "lin-load")

    create_resp = client.post(
        "/api/v1/workflows",
        json={
            "name": "linear-etl",
            "nodes": [
                {"node_key": "extract", "job_id": j1, "label": "Extract"},
                {"node_key": "transform", "job_id": j2, "label": "Transform"},
                {"node_key": "load", "job_id": j3, "label": "Load"},
            ],
            "dependencies": [
                {"parent_node_key": "extract", "child_node_key": "transform"},
                {"parent_node_key": "transform", "child_node_key": "load"},
            ],
        },
        headers=dev_headers,
    )
    assert create_resp.status_code == 201
    wf = create_resp.json()
    assert wf["topological_order"] == ["extract", "transform", "load"]
    assert wf["execution_levels"] == [["extract"], ["transform"], ["load"]]
    # React Flow compatibility
    assert len(wf["graph"]["nodes"]) == 3
    assert len(wf["graph"]["edges"]) == 2
    assert {"id", "type", "position", "data"} <= set(wf["graph"]["nodes"][0].keys())
    assert {"x", "y"} == set(wf["graph"]["nodes"][0]["position"].keys())
    assert {"id", "source", "target", "animated"} <= set(wf["graph"]["edges"][0].keys())

    # Trigger run: ONLY extract should be queued initially.
    run_resp = client.post(
        f"/api/v1/workflows/{wf['id']}/run",
        json={"idempotency_key": "linear-run-1"},
        headers=dev_headers,
    )
    assert run_resp.status_code == 201
    run = run_resp.json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    assert by_key["extract"]["status"] == "queued"
    assert by_key["transform"]["status"] == "pending"
    assert by_key["load"]["status"] == "pending"

    # Execute extract -> transform unlocks!
    execute_job_run(
        job_run_id=uuid.UUID(by_key["extract"]["job_run_id"]),
        worker_name="worker-1",
        session_factory=sf,
    )
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    assert by_key["extract"]["status"] == "completed"
    assert by_key["transform"]["status"] == "queued"
    assert by_key["load"]["status"] == "pending"

    # Execute transform -> load unlocks!
    execute_job_run(
        job_run_id=uuid.UUID(by_key["transform"]["job_run_id"]),
        worker_name="worker-2",
        session_factory=sf,
    )
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    assert by_key["load"]["status"] == "queued"

    # Execute load -> workflow COMPLETED!
    execute_job_run(
        job_run_id=uuid.UUID(by_key["load"]["job_run_id"]),
        worker_name="worker-3",
        session_factory=sf,
    )
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    assert run["status"] == "completed"
    assert all(nr["status"] == "completed" for nr in run["node_runs"])
    assert all(n["data"]["status"] == "completed" for n in run["graph"]["nodes"])


def test_parallel_and_multiple_parent_diamond_workflow(
    client: TestClient,
    db_engine: Engine,
    dev_headers: dict[str, str],
) -> None:
    """Diamond DAG: A -> B, A -> C, B -> D, C -> D."""
    sf = _sf(db_engine)
    ja = _create_job(client, dev_headers, "dia-a")
    jb = _create_job(client, dev_headers, "dia-b")
    jc = _create_job(client, dev_headers, "dia-c")
    jd = _create_job(client, dev_headers, "dia-d")

    wf = client.post(
        "/api/v1/workflows",
        json={
            "name": "diamond-dag",
            "nodes": [
                {"node_key": "a", "job_id": ja},
                {"node_key": "b", "job_id": jb},
                {"node_key": "c", "job_id": jc},
                {"node_key": "d", "job_id": jd},
            ],
            "dependencies": [
                {"parent_node_key": "a", "child_node_key": "b"},
                {"parent_node_key": "a", "child_node_key": "c"},
                {"parent_node_key": "b", "child_node_key": "d"},
                {"parent_node_key": "c", "child_node_key": "d"},
            ],
        },
        headers=dev_headers,
    ).json()
    assert wf["execution_levels"] == [["a"], ["b", "c"], ["d"]]

    run = client.post(f"/api/v1/workflows/{wf['id']}/run", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    execute_job_run(
        job_run_id=uuid.UUID(by_key["a"]["job_run_id"]),
        worker_name="worker-1",
        session_factory=sf,
    )

    # Both B and C must now be QUEUED in parallel while D stays PENDING.
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    assert by_key["b"]["status"] == "queued"
    assert by_key["c"]["status"] == "queued"
    assert by_key["d"]["status"] == "pending"

    # Completing ONLY B must NOT unlock D yet.
    execute_job_run(
        job_run_id=uuid.UUID(by_key["b"]["job_run_id"]),
        worker_name="worker-2",
        session_factory=sf,
    )
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    assert by_key["b"]["status"] == "completed"
    assert by_key["d"]["status"] == "pending"

    # Completing C unlocks D!
    execute_job_run(
        job_run_id=uuid.UUID(by_key["c"]["job_run_id"]),
        worker_name="worker-3",
        session_factory=sf,
    )
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    assert by_key["d"]["status"] == "queued"

    execute_job_run(
        job_run_id=uuid.UUID(by_key["d"]["job_run_id"]),
        worker_name="worker-1",
        session_factory=sf,
    )
    run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    assert run["status"] == "completed"


def test_failed_parent_blocks_downstream_nodes(
    client: TestClient,
    db_engine: Engine,
    dev_headers: dict[str, str],
) -> None:
    sf = _sf(db_engine)
    # Invalid calculate_stats payload causes deterministic handler validation failure.
    bad_parent = _create_job(
        client,
        dev_headers,
        "fail-parent",
        job_type=JobType.CALCULATE_STATS.value,
        payload={"values": []},
    )
    child_1 = _create_job(client, dev_headers, "child-1")
    child_2 = _create_job(client, dev_headers, "child-2")

    wf = client.post(
        "/api/v1/workflows",
        json={
            "name": "failing-dag",
            "nodes": [
                {"node_key": "parent", "job_id": bad_parent},
                {"node_key": "child1", "job_id": child_1},
                {"node_key": "child2", "job_id": child_2},
            ],
            "dependencies": [
                {"parent_node_key": "parent", "child_node_key": "child1"},
                {"parent_node_key": "child1", "child_node_key": "child2"},
            ],
        },
        headers=dev_headers,
    ).json()

    run = client.post(f"/api/v1/workflows/{wf['id']}/run", headers=dev_headers).json()
    by_key = {nr["node_key"]: nr for nr in run["node_runs"]}
    execute_job_run(
        job_run_id=uuid.UUID(by_key["parent"]["job_run_id"]),
        worker_name="worker-1",
        session_factory=sf,
    )

    final_run = client.get(f"/api/v1/workflow-runs/{run['id']}", headers=dev_headers).json()
    assert final_run["status"] == "failed"
    final_by_key = {nr["node_key"]: nr for nr in final_run["node_runs"]}
    assert final_by_key["parent"]["status"] == "failed"
    assert final_by_key["child1"]["status"] == WorkflowNodeRunStatus.BLOCKED.value
    assert final_by_key["child2"]["status"] == WorkflowNodeRunStatus.BLOCKED.value
    assert final_by_key["child1"]["job_run_id"] is None


def test_duplicate_execution_prevention_and_scheduled_workflow(
    client: TestClient,
    db_engine: Engine,
    db_session: Session,
    dev_headers: dict[str, str],
) -> None:
    sf = _sf(db_engine)
    j1 = _create_job(client, dev_headers, "sched-wf-job")

    create_resp = client.post(
        "/api/v1/workflows",
        json={
            "name": "scheduled-dag",
            "cron_expression": "0 * * * *",
            "timezone": "UTC",
            "nodes": [{"node_key": "only_step", "job_id": j1}],
            "dependencies": [],
        },
        headers=dev_headers,
    )
    assert create_resp.status_code == 201
    wf_id = uuid.UUID(create_resp.json()["id"])

    # Duplicate manual run with same idempotency_key returns 409.
    first = client.post(
        f"/api/v1/workflows/{wf_id}/run",
        json={"idempotency_key": "dup-wf-key"},
        headers=dev_headers,
    )
    assert first.status_code == 201
    dup = client.post(
        f"/api/v1/workflows/{wf_id}/run",
        json={"idempotency_key": "dup-wf-key"},
        headers=dev_headers,
    )
    assert dup.status_code == 409

    # Calling advance_workflow_run again dispatches zero extra JobRuns.
    extra = advance_workflow_run(db_session, workflow_run_id=uuid.UUID(first.json()["id"]))
    assert extra == []

    # Trigger scheduled workflow via SchedulerEngine.
    due_at = datetime(2027, 9, 1, 10, 0, tzinfo=UTC)
    wf = db_session.get(Workflow, wf_id)
    assert wf is not None
    wf.next_run_at = due_at
    db_session.commit()

    scheduler = SchedulerEngine(session_factory=sf)
    tick_1 = scheduler.run_once(now=due_at + timedelta(seconds=5))
    assert tick_1.claimed_schedules == 1

    # Second tick / restart must NOT create a duplicate scheduled workflow run.
    tick_2 = scheduler.run_once(now=due_at + timedelta(seconds=10))
    assert tick_2.claimed_schedules == 0

    scheduled_runs = list(
        db_session.scalars(
            select(WorkflowRun).where(
                WorkflowRun.workflow_id == wf_id,
                WorkflowRun.trigger_type == "scheduled",
            )
        ).all()
    )
    assert len(scheduled_runs) == 1
    assert scheduled_runs[0].status == WorkflowRunStatus.RUNNING

    # Delete workflow cascades cleanly.
    assert client.delete(f"/api/v1/workflows/{wf_id}", headers=dev_headers).status_code == 204
    assert client.get(f"/api/v1/workflows/{wf_id}", headers=dev_headers).status_code == 404
