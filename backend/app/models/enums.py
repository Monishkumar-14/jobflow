"""Domain enumerations shared across models, schemas, and services."""

from enum import StrEnum


class JobType(StrEnum):
    """Allowlisted job types. Arbitrary shell execution is explicitly prohibited."""

    SAMPLE_REPORT = "sample_report"
    SAMPLE_CSV = "sample_csv"
    CALCULATE_STATS = "calculate_stats"
    DATA_BACKUP = "data_backup"
    LONG_RUNNING_COMPUTATION = "long_running_computation"
    HTTP_REQUEST = "http_request"
    DATA_SYNC = "data_sync"
    EMAIL_NOTIFICATION = "email_notification"
    REPORT_GENERATION = "report_generation"
    CACHE_CLEANUP = "cache_cleanup"
    HEALTH_PING = "health_ping"
    NOOP = "noop"


class JobStatus(StrEnum):
    """Lifecycle status of a job definition."""

    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class ScheduleType(StrEnum):
    """Supported execution schedule strategies."""

    IMMEDIATE = "immediate"
    ONCE = "once"
    CRON = "cron"


class ScheduleStatus(StrEnum):
    """Lifecycle status of a schedule definition."""

    ACTIVE = "active"
    PAUSED = "paused"
    DISABLED = "disabled"
    COMPLETED = "completed"
    ERROR = "error"


class PriorityLevel(StrEnum):
    """Semantic priority levels mapped onto numeric priority (1-10)."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


PRIORITY_LEVEL_TO_INT: dict[PriorityLevel, int] = {
    PriorityLevel.CRITICAL: 10,
    PriorityLevel.HIGH: 8,
    PriorityLevel.MEDIUM: 5,
    PriorityLevel.LOW: 2,
}


def priority_int_to_level(value: int) -> PriorityLevel:
    """Map a numeric priority (1-10) onto its semantic PriorityLevel."""
    if value >= 9:
        return PriorityLevel.CRITICAL
    if value >= 7:
        return PriorityLevel.HIGH
    if value >= 4:
        return PriorityLevel.MEDIUM
    return PriorityLevel.LOW


class MisfirePolicy(StrEnum):
    """Defines how the scheduler handles occurrences missed during downtime."""

    SKIP = "skip"
    RUN_ONCE = "run_once"
    CATCH_UP = "catch_up"


class RunStatus(StrEnum):
    """Execution lifecycle status of an individual job run."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class OutboxStatus(StrEnum):
    """Delivery state of a transactional outbox event destined for the message broker."""

    PENDING = "pending"
    PUBLISHED = "published"
    FAILED = "failed"


class LogLevel(StrEnum):
    """Structured severity levels for job execution logs."""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class UserRole(StrEnum):
    """Role-based access control levels."""

    ADMIN = "admin"
    DEVELOPER = "developer"
    VIEWER = "viewer"


class AuditStatus(StrEnum):
    """Outcome recorded on an audit log entry."""

    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


class WorkflowRunStatus(StrEnum):
    """Overall lifecycle status of a DAG workflow execution."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowNodeRunStatus(StrEnum):
    """Execution status of an individual node within a WorkflowRun."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class FailureKind(StrEnum):
    """Classifies whether a failure can be retried automatically or is permanent."""

    RETRYABLE = "retryable"
    PERMANENT = "permanent"
    TIMEOUT = "timeout"
    WORKER_CRASH = "worker_crash"


class DeadLetterStatus(StrEnum):
    """Resolution lifecycle state for a dead-lettered job run."""

    UNRESOLVED = "unresolved"
    REQUEUED = "requeued"
    DISMISSED = "dismissed"


class WorkerStatus(StrEnum):
    """Operational state of a registered distributed worker."""

    ONLINE = "online"
    IDLE = "idle"
    BUSY = "busy"
    OFFLINE = "offline"
    DRAINING = "draining"
