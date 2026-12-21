"""Root router aggregating versioned API routers."""

from fastapi import APIRouter

from app.api.v1 import (
    auth,
    job_runs,
    jobs,
    metrics,
    recovery,
    schedules,
    stream,
    workers,
    workflows,
)

api_v1_router = APIRouter()
api_v1_router.include_router(auth.router)
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(schedules.router)
api_v1_router.include_router(job_runs.router)
api_v1_router.include_router(workers.router)
api_v1_router.include_router(workflows.router)
api_v1_router.include_router(recovery.router)
api_v1_router.include_router(metrics.api_router)
api_v1_router.include_router(stream.router)
