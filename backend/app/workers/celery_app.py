"""Celery application configured for Redis broker, JSON-only safety, and priority queues."""

import logging
import uuid
from typing import Any

from celery import Celery
from celery.signals import worker_ready, worker_shutdown
from kombu import Queue

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.workers.heartbeat import HeartbeatReporter, mark_worker_offline, register_worker
from app.workers.queues import PRIORITY_QUEUES

logger = logging.getLogger(__name__)

_runtime_worker_id: uuid.UUID | None = None
_heartbeat_reporter: HeartbeatReporter | None = None


def get_runtime_worker_id() -> uuid.UUID | None:
    return _runtime_worker_id


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "jobflow",
        broker=settings.effective_broker_url,
        backend=settings.effective_result_backend,
        include=["app.workers.tasks"],
    )

    app.conf.update(
        # Security: strictly JSON serialization (never pickle).
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        # Timestamps in UTC everywhere.
        timezone="UTC",
        enable_utc=True,
        # Priority-aware queues.
        task_queues=tuple(Queue(name, routing_key=name) for name in PRIORITY_QUEUES),
        task_default_queue="medium",
        task_default_routing_key="medium",
        # Reliability & fairness.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        worker_send_task_events=True,
        task_soft_time_limit=settings.celery_task_soft_time_limit_seconds,
        task_time_limit=settings.celery_task_soft_time_limit_seconds + 15,
        broker_connection_retry_on_startup=True,
        result_expires=3600,
    )
    return app


celery_app = create_celery_app()


@worker_ready.connect
def _on_worker_ready(**_kwargs: Any) -> None:
    global _runtime_worker_id, _heartbeat_reporter
    settings = get_settings()
    configure_logging(level=settings.log_level, log_format=settings.log_format)

    queues = [q.strip() for q in settings.worker_queues.split(",") if q.strip()]
    worker = register_worker(
        SessionLocal,
        worker_name=settings.worker_name,
        concurrency=settings.worker_concurrency,
        queues=queues,
        version=settings.app_version,
    )
    _runtime_worker_id = worker.id
    _heartbeat_reporter = HeartbeatReporter(
        session_factory=SessionLocal,
        worker_id=worker.id,
        interval_seconds=settings.worker_heartbeat_interval_seconds,
    )
    _heartbeat_reporter.start()
    logger.info(
        "JobFlow Celery worker registered and ready",
        extra={
            "worker_id": str(worker.id),
            "worker_name": worker.name,
            "queues": queues,
            "concurrency": settings.worker_concurrency,
        },
    )


@worker_shutdown.connect
def _on_worker_shutdown(**_kwargs: Any) -> None:
    global _heartbeat_reporter
    if _heartbeat_reporter is not None:
        _heartbeat_reporter.stop()
        _heartbeat_reporter = None
    if _runtime_worker_id is not None:
        mark_worker_offline(SessionLocal, worker_id=_runtime_worker_id)
        logger.info(
            "JobFlow Celery worker shut down gracefully",
            extra={"worker_id": str(_runtime_worker_id)},
        )
