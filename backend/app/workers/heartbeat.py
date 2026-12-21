"""Worker registration, status updates, and periodic background heartbeats."""

import logging
import socket
import threading
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models.enums import WorkerStatus
from app.models.worker import Worker
from app.workers.registry import task_registry

logger = logging.getLogger(__name__)


def register_worker(
    session_factory: sessionmaker[Session],
    *,
    worker_name: str,
    concurrency: int,
    queues: list[str],
    version: str = "0.4.0",
    hostname: str | None = None,
) -> Worker:
    """Register or re-activate a distributed worker record in the database."""
    now = datetime.now(UTC)
    host = hostname or socket.gethostname()
    capabilities = task_registry.list_capabilities()

    with session_factory() as db:
        worker = db.scalar(select(Worker).where(Worker.name == worker_name))
        if worker is None:
            worker = Worker(
                name=worker_name,
                hostname=host,
                status=WorkerStatus.IDLE,
                concurrency=concurrency,
                active_tasks=0,
                capabilities=capabilities,
                queues=queues,
                version=version,
                last_heartbeat_at=now,
                registered_at=now,
            )
        else:
            worker.hostname = host
            worker.status = WorkerStatus.IDLE
            worker.concurrency = concurrency
            worker.active_tasks = 0
            worker.capabilities = capabilities
            worker.queues = queues
            worker.version = version
            worker.last_heartbeat_at = now
        db.add(worker)
        db.commit()
        db.refresh(worker)
        return worker


def send_heartbeat(
    session_factory: sessionmaker[Session],
    *,
    worker_id: uuid.UUID,
    active_tasks: int | None = None,
) -> Worker | None:
    """Update a worker's heartbeat timestamp and dynamically compute IDLE vs BUSY."""
    now = datetime.now(UTC)
    with session_factory() as db:
        worker = db.get(Worker, worker_id)
        if worker is None:
            return None
        if active_tasks is not None:
            worker.active_tasks = max(0, active_tasks)
        worker.last_heartbeat_at = now
        if worker.status not in {WorkerStatus.OFFLINE, WorkerStatus.DRAINING}:
            worker.status = WorkerStatus.BUSY if worker.active_tasks > 0 else WorkerStatus.IDLE
        db.add(worker)
        db.commit()
        db.refresh(worker)
        return worker


def mark_worker_offline(
    session_factory: sessionmaker[Session],
    *,
    worker_id: uuid.UUID,
) -> None:
    """Mark a worker OFFLINE on graceful shutdown."""
    now = datetime.now(UTC)
    with session_factory() as db:
        worker = db.get(Worker, worker_id)
        if worker is None:
            return
        worker.status = WorkerStatus.OFFLINE
        worker.active_tasks = 0
        worker.last_heartbeat_at = now
        db.add(worker)
        db.commit()


class HeartbeatReporter:
    """Background daemon thread emitting periodic worker heartbeats."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        worker_id: uuid.UUID,
        interval_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._worker_id = worker_id
        self._interval = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name=f"heartbeat-{self._worker_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def _loop(self) -> None:
        while not self._stop_event.wait(timeout=self._interval):
            try:
                send_heartbeat(self._session_factory, worker_id=self._worker_id)
            except Exception as exc:
                logger.warning(
                    "Worker heartbeat failed",
                    extra={"worker_id": str(self._worker_id), "error": str(exc)},
                )
