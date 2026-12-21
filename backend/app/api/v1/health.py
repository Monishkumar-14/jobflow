"""Health, liveness, and readiness probes reporting application, DB, and Redis status."""

import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import check_database_connection, get_db
from app.schemas.common import DatabaseHealth, HealthResponse

router = APIRouter(tags=["Health"])


def _check_redis(redis_url: str) -> tuple[bool, float | None, str | None]:
    start = time.perf_counter()
    try:
        import redis

        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return True, latency_ms, None
    except Exception:
        # Never expose Redis URLs, credentials, or raw stack details in probe responses.
        return False, None, "Redis connection failed."


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Application and database health check",
    responses={
        status.HTTP_200_OK: {"description": "Service and database are healthy."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database is unreachable."},
    },
)
def health_check(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Return service metadata and live database connectivity status."""
    db_ok, latency_ms, db_error = check_database_connection(db)
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(UTC),
        database=DatabaseHealth(
            status="connected" if db_ok else "disconnected",
            latency_ms=latency_ms,
            error=db_error,
        ),
    )


@router.get(
    "/health/live",
    summary="Lightweight process liveness probe",
)
def liveness_probe(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Return 200 OK as long as the API process event loop is responsive."""
    return {
        "status": "alive",
        "service": settings.app_name,
        "version": settings.app_version,
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get(
    "/health/ready",
    summary="Readiness probe verifying database (and optional Redis) connectivity",
    responses={
        status.HTTP_200_OK: {"description": "Service is ready to accept traffic."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "A required dependency is down."},
    },
)
def readiness_probe(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Check dependencies required to serve traffic safely."""
    db_ok, db_latency, db_error = check_database_connection(db)
    checks: dict[str, Any] = {
        "database": {
            "status": "connected" if db_ok else "disconnected",
            "latency_ms": db_latency,
            "error": db_error,
        }
    }
    ready = db_ok

    if settings.readiness_check_redis:
        redis_ok, redis_latency, redis_error = _check_redis(settings.redis_url)
        checks["redis"] = {
            "status": "connected" if redis_ok else "disconnected",
            "latency_ms": redis_latency,
            "error": redis_error,
        }
        ready = ready and redis_ok

    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if ready else "not_ready",
        "service": settings.app_name,
        "version": settings.app_version,
        "timestamp": datetime.now(UTC).isoformat(),
        "checks": checks,
    }
