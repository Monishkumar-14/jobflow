"""Allowlisted task handler registry mapping JobType values to validated callables."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.models.enums import JobType
from app.workers.handlers import (
    CalculateStatsParams,
    DataBackupParams,
    ExecutionContext,
    GenericSafeParams,
    LongRunningComputationParams,
    SampleCsvParams,
    SampleReportParams,
    handle_calculate_stats,
    handle_data_backup,
    handle_health_ping,
    handle_long_running_computation,
    handle_noop,
    handle_sample_csv,
    handle_sample_report,
    handle_simulated_legacy,
)


@dataclass(frozen=True, slots=True)
class RegisteredHandler:
    """Metadata and callable for a predefined safe job type."""

    job_type: JobType
    params_model: type[BaseModel]
    handler: Callable[[Any, ExecutionContext], dict[str, Any]]
    description: str


class TaskHandlerRegistry:
    """Registry enforcing allowlisted job types and strict parameter validation."""

    def __init__(self) -> None:
        self._handlers: dict[JobType, RegisteredHandler] = {}

    def register(
        self,
        job_type: JobType,
        *,
        params_model: type[BaseModel],
        handler: Callable[[Any, ExecutionContext], dict[str, Any]],
        description: str,
    ) -> None:
        self._handlers[job_type] = RegisteredHandler(
            job_type=job_type,
            params_model=params_model,
            handler=handler,
            description=description,
        )

    def get(self, job_type: JobType) -> RegisteredHandler:
        if job_type not in self._handlers:
            raise KeyError(f"No registered handler for job_type '{job_type.value}'.")
        return self._handlers[job_type]

    def list_capabilities(self) -> list[str]:
        return sorted(job_type.value for job_type in self._handlers)


def build_default_registry() -> TaskHandlerRegistry:
    registry = TaskHandlerRegistry()
    registry.register(
        JobType.SAMPLE_REPORT,
        params_model=SampleReportParams,
        handler=handle_sample_report,
        description="Generate a synthetic operations/sales summary report.",
    )
    registry.register(
        JobType.SAMPLE_CSV,
        params_model=SampleCsvParams,
        handler=handle_sample_csv,
        description="Safely parse and summarize an inline or generated sample CSV.",
    )
    registry.register(
        JobType.CALCULATE_STATS,
        params_model=CalculateStatsParams,
        handler=handle_calculate_stats,
        description="Compute descriptive statistics over a numeric dataset.",
    )
    registry.register(
        JobType.DATA_BACKUP,
        params_model=DataBackupParams,
        handler=handle_data_backup,
        description="Simulate a chunked dataset backup with SHA-256 manifest checksum.",
    )
    registry.register(
        JobType.LONG_RUNNING_COMPUTATION,
        params_model=LongRunningComputationParams,
        handler=handle_long_running_computation,
        description="Simulate a bounded multi-step computation with timeout & cancel checks.",
    )
    registry.register(
        JobType.REPORT_GENERATION,
        params_model=GenericSafeParams,
        handler=handle_simulated_legacy,
        description="Simulated report generation handler.",
    )
    registry.register(
        JobType.DATA_SYNC,
        params_model=GenericSafeParams,
        handler=handle_simulated_legacy,
        description="Simulated data sync handler.",
    )
    registry.register(
        JobType.EMAIL_NOTIFICATION,
        params_model=GenericSafeParams,
        handler=handle_simulated_legacy,
        description="Simulated email notification handler.",
    )
    registry.register(
        JobType.CACHE_CLEANUP,
        params_model=GenericSafeParams,
        handler=handle_simulated_legacy,
        description="Simulated cache cleanup handler.",
    )
    registry.register(
        JobType.HTTP_REQUEST,
        params_model=GenericSafeParams,
        handler=handle_simulated_legacy,
        description="Simulated outbound HTTP request handler.",
    )
    registry.register(
        JobType.HEALTH_PING,
        params_model=GenericSafeParams,
        handler=handle_health_ping,
        description="Lightweight worker health ping.",
    )
    registry.register(
        JobType.NOOP,
        params_model=GenericSafeParams,
        handler=handle_noop,
        description="No-op diagnostic job.",
    )
    return registry


task_registry = build_default_registry()
