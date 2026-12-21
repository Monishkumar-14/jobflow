"""Metrics endpoints: Prometheus /metrics and authenticated JSON /api/v1/metrics/summary."""

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.db.session import get_db
from app.models.user import User
from app.monitoring.metrics import compute_metrics_summary, render_prometheus_metrics

prometheus_router = APIRouter(tags=["Monitoring"])
api_router = APIRouter(prefix="/metrics", tags=["Monitoring"])


@prometheus_router.get(
    "/metrics",
    summary="Prometheus metrics scrape endpoint",
    include_in_schema=True,
)
def prometheus_metrics(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Expose low-cardinality operational metrics in Prometheus exposition format."""
    if not settings.metrics_enabled:
        return Response(status_code=status.HTTP_404_NOT_FOUND)

    if settings.metrics_bearer_token:
        expected = f"Bearer {settings.metrics_bearer_token}"
        if not secrets.compare_digest(authorization or "", expected):
            raise UnauthorizedError("Invalid metrics scrape credentials.")

    payload, content_type = render_prometheus_metrics(db)
    return Response(content=payload, media_type=content_type)


@api_router.get(
    "/summary",
    summary="Aggregated real-time observability metrics summary",
)
def metrics_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return RBAC-scoped queue backlog, throughput, rates, worker health, and recovery stats."""
    return compute_metrics_summary(db, current_user=current_user)
