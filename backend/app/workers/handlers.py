"""Predefined safe, allowlisted job handlers.

Security invariant: No handler executes shell commands, eval/exec, or accesses
arbitrary host filesystem paths.
"""

import csv
import hashlib
import io
import math
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import LogLevel


class TaskExecutionTimeoutError(TimeoutError):
    """Raised when a handler exceeds its cooperative execution deadline."""


class TaskCancelledError(RuntimeError):
    """Raised when a running job run is cancelled cooperatively."""


class RetryableJobError(RuntimeError):
    """Raised for transient failures eligible for automatic exponential-backoff retry."""


class PermanentJobError(RuntimeError):
    """Raised for permanent failures that must not be retried automatically."""


@dataclass(slots=True)
class ExecutionContext:
    """Context passed to every task handler for structured logging and cancellation."""

    job_run_id: str
    job_name: str
    worker_name: str
    deadline_monotonic: float
    log: Callable[[LogLevel, str, dict[str, Any] | None], None]
    is_cancelled: Callable[[], bool]

    def check_control_signals(self) -> None:
        if self.is_cancelled():
            raise TaskCancelledError("Job run was cancelled.")
        if time.monotonic() >= self.deadline_monotonic:
            raise TaskExecutionTimeoutError("Job execution exceeded configured timeout.")


# --- Parameter schemas (validated strictly before handler execution) ---


class SampleReportParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_name: str = Field(default="daily-operations-summary", min_length=1, max_length=120)
    rows: int = Field(default=50, ge=1, le=10_000)
    format: Literal["json", "csv", "summary"] = Field(default="summary")


class SampleCsvParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csv_content: str | None = Field(default=None, max_length=50_000)
    sample_rows: int = Field(default=25, ge=1, le=5_000)


class CalculateStatsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: list[float] = Field(..., min_length=1, max_length=10_000)


class DataBackupParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_dataset: str = Field(default="jobflow_analytics", min_length=1, max_length=100)
    destination_bucket: str = Field(default="simulated-archive-01", min_length=1, max_length=100)
    record_count: int = Field(default=1_000, ge=1, le=100_000)
    chunks: int = Field(default=4, ge=1, le=20)


class LongRunningComputationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    iterations: int = Field(default=10_000, ge=1, le=500_000)
    steps: int = Field(default=5, ge=1, le=20)
    step_delay_seconds: float = Field(default=0.02, ge=0.0, le=2.0)


class GenericSafeParams(BaseModel):
    model_config = ConfigDict(extra="allow")


# --- Safe handler implementations ---


def handle_sample_report(params: SampleReportParams, ctx: ExecutionContext) -> dict[str, Any]:
    ctx.log(
        LogLevel.INFO,
        f"Generating sample report '{params.report_name}'",
        {"rows": params.rows, "format": params.format},
    )
    total_revenue = round(sum((i * 19.75) % 500 + 25.0 for i in range(1, params.rows + 1)), 2)
    avg_order = round(total_revenue / params.rows, 2)
    ctx.check_control_signals()

    return {
        "report_name": params.report_name,
        "format": params.format,
        "row_count": params.rows,
        "metrics": {
            "total_revenue": total_revenue,
            "average_order_value": avg_order,
        },
        "worker": ctx.worker_name,
    }


def handle_sample_csv(params: SampleCsvParams, ctx: ExecutionContext) -> dict[str, Any]:
    if params.csv_content is not None:
        raw_csv = params.csv_content.strip()
    else:
        lines = ["id,category,amount"]
        categories = ("compute", "storage", "network")
        for idx in range(1, params.sample_rows + 1):
            lines.append(f"{idx},{categories[idx % 3]},{round((idx * 3.5) % 100 + 1, 2)}")
        raw_csv = "\n".join(lines)

    reader = csv.DictReader(io.StringIO(raw_csv))
    headers = list(reader.fieldnames or [])
    rows = list(reader)
    ctx.check_control_signals()

    numeric_sums: dict[str, float] = {}
    null_counts: dict[str, int] = {col: 0 for col in headers}
    for row in rows:
        for col in headers:
            val = (row.get(col) or "").strip()
            if not val:
                null_counts[col] += 1
                continue
            try:
                num = float(val)
                if math.isfinite(num):
                    numeric_sums[col] = round(numeric_sums.get(col, 0.0) + num, 4)
            except ValueError:
                pass

    ctx.log(
        LogLevel.INFO,
        "Processed sample CSV dataset",
        {"row_count": len(rows), "columns": headers},
    )
    return {
        "row_count": len(rows),
        "columns": headers,
        "numeric_sums": numeric_sums,
        "null_counts": null_counts,
        "worker": ctx.worker_name,
    }


def handle_calculate_stats(params: CalculateStatsParams, ctx: ExecutionContext) -> dict[str, Any]:
    values = params.values
    if any(not math.isfinite(v) for v in values):
        raise ValueError("All numeric values must be finite numbers.")
    ctx.check_control_signals()

    result = {
        "count": len(values),
        "sum": round(sum(values), 6),
        "min": min(values),
        "max": max(values),
        "mean": round(statistics.fmean(values), 6),
        "median": round(float(statistics.median(values)), 6),
        "stdev": round(statistics.stdev(values), 6) if len(values) > 1 else 0.0,
        "worker": ctx.worker_name,
    }
    ctx.log(LogLevel.INFO, "Calculated summary statistics", {"count": len(values)})
    return result


def handle_data_backup(params: DataBackupParams, ctx: ExecutionContext) -> dict[str, Any]:
    ctx.log(
        LogLevel.INFO,
        f"Starting simulated backup of '{params.source_dataset}'",
        {"destination_bucket": params.destination_bucket, "chunks": params.chunks},
    )
    digest = hashlib.sha256()
    records_per_chunk = max(1, params.record_count // params.chunks)

    for chunk_idx in range(1, params.chunks + 1):
        ctx.check_control_signals()
        chunk_marker = f"{params.source_dataset}:{chunk_idx}:{records_per_chunk}".encode()
        digest.update(chunk_marker)
        ctx.log(
            LogLevel.INFO,
            f"Simulated backup chunk {chunk_idx}/{params.chunks} verified",
            {"chunk": chunk_idx},
        )

    return {
        "source_dataset": params.source_dataset,
        "destination_bucket": params.destination_bucket,
        "record_count": params.record_count,
        "chunks_processed": params.chunks,
        "manifest_sha256": digest.hexdigest(),
        "simulated": True,
        "worker": ctx.worker_name,
    }


def handle_long_running_computation(
    params: LongRunningComputationParams,
    ctx: ExecutionContext,
) -> dict[str, Any]:
    ctx.log(
        LogLevel.INFO,
        "Starting long-running computation simulation",
        {
            "iterations": params.iterations,
            "steps": params.steps,
            "step_delay_seconds": params.step_delay_seconds,
        },
    )
    per_step = max(1, params.iterations // params.steps)
    accumulator = 0

    for step in range(1, params.steps + 1):
        ctx.check_control_signals()
        for i in range(per_step):
            accumulator = (accumulator + (step * 31 + i)) % 1_000_000_007
        if params.step_delay_seconds > 0:
            time.sleep(params.step_delay_seconds)
            ctx.check_control_signals()
        ctx.log(
            LogLevel.INFO,
            f"Completed computation step {step}/{params.steps}",
            {"step": step, "partial_checksum": accumulator},
        )

    return {
        "steps_completed": params.steps,
        "iterations_approx": per_step * params.steps,
        "checksum": accumulator,
        "worker": ctx.worker_name,
    }


def handle_noop(params: GenericSafeParams, ctx: ExecutionContext) -> dict[str, Any]:
    ctx.check_control_signals()
    ctx.log(LogLevel.INFO, f"Executed noop handler for job '{ctx.job_name}'", None)
    return {
        "status": "ok",
        "params_keys": sorted(params.model_dump().keys()),
        "worker": ctx.worker_name,
    }


def handle_health_ping(_params: GenericSafeParams, ctx: ExecutionContext) -> dict[str, Any]:
    ctx.check_control_signals()
    ctx.log(LogLevel.INFO, "Executed health ping handler", {"worker": ctx.worker_name})
    return {"ping": "pong", "worker": ctx.worker_name}


def handle_simulated_legacy(params: GenericSafeParams, ctx: ExecutionContext) -> dict[str, Any]:
    ctx.check_control_signals()
    ctx.log(
        LogLevel.INFO,
        f"Executed simulated safe handler for '{ctx.job_name}'",
        {"worker": ctx.worker_name},
    )
    return {
        "simulated": True,
        "job_name": ctx.job_name,
        "received_keys": sorted(params.model_dump().keys()),
        "worker": ctx.worker_name,
    }
