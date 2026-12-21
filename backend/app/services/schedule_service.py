"""Business logic for schedule management, lifecycle transitions, and job triggering."""

import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.models.enums import (
    PRIORITY_LEVEL_TO_INT,
    AuditStatus,
    JobStatus,
    PriorityLevel,
    RunStatus,
    ScheduleStatus,
    ScheduleType,
    UserRole,
)
from app.models.job import Job
from app.models.job_run import JobRun
from app.models.schedule import Schedule
from app.models.user import User
from app.repositories.job_repository import JobRepository
from app.repositories.job_run_repository import JobRunRepository
from app.repositories.schedule_repository import ScheduleRepository
from app.scheduler.cron import (
    InvalidCronError,
    InvalidTimezoneError,
    build_immediate_occurrence_id,
    compute_next_cron_run,
    ensure_utc,
    validate_cron_expression,
)
from app.schemas.job_run import TriggerJobRequest
from app.schemas.schedule import ScheduleCreate, ScheduleUpdate
from app.services.audit_service import AuditService, ClientContext


def _resolve_priority(
    *,
    priority: int | None,
    priority_level: PriorityLevel | None,
    fallback: int,
) -> int:
    if priority_level is not None:
        return PRIORITY_LEVEL_TO_INT[priority_level]
    if priority is not None:
        return priority
    return fallback


class ScheduleService:
    """Orchestrates schedules, RBAC ownership checks, and immediate job run triggers."""

    def __init__(
        self,
        schedule_repo: ScheduleRepository,
        job_repo: JobRepository,
        run_repo: JobRunRepository,
        audit_service: AuditService,
    ) -> None:
        self._schedule_repo = schedule_repo
        self._job_repo = job_repo
        self._run_repo = run_repo
        self._audit = audit_service

    def create_schedule(
        self,
        payload: ScheduleCreate,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Schedule:
        job = self._get_job_or_404(payload.job_id)
        self._ensure_can_manage_job(
            job,
            current_user=current_user,
            operation="schedule.create",
            client_context=client_context,
        )

        now = datetime.now(UTC)
        next_run_at = self._compute_initial_next_run(
            schedule_type=payload.schedule_type,
            cron_expression=payload.cron_expression,
            run_at=payload.run_at,
            timezone_name=payload.timezone,
            now_utc=now,
        )
        priority = _resolve_priority(
            priority=payload.priority,
            priority_level=payload.priority_level,
            fallback=job.priority,
        )

        schedule = self._schedule_repo.create(
            {
                "job_id": job.id,
                "schedule_type": payload.schedule_type,
                "status": ScheduleStatus.ACTIVE,
                "priority": priority,
                "cron_expression": payload.cron_expression,
                "run_at": payload.run_at,
                "timezone": payload.timezone,
                "misfire_policy": payload.misfire_policy,
                "misfire_grace_seconds": payload.misfire_grace_seconds,
                "is_active": True,
                "next_run_at": next_run_at,
            }
        )
        self._audit.record(
            action="schedule.created",
            resource_type="schedule",
            resource_id=schedule.id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={
                "job_id": str(job.id),
                "schedule_type": schedule.schedule_type.value,
                "timezone": schedule.timezone,
                "priority": schedule.priority,
            },
        )
        return schedule

    def get_schedule(
        self,
        schedule_id: uuid.UUID,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Schedule:
        schedule = self._get_schedule_or_404(schedule_id)
        job = self._get_job_or_404(schedule.job_id)
        self._ensure_can_read_job(
            job,
            current_user=current_user,
            resource_type="schedule",
            resource_id=schedule.id,
            client_context=client_context,
        )
        return schedule

    def list_schedules(
        self,
        *,
        current_user: User,
        limit: int,
        offset: int,
        job_id: uuid.UUID | None = None,
        status: ScheduleStatus | None = None,
        schedule_type: ScheduleType | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[Schedule], int]:
        owner_id: uuid.UUID | None = None
        viewer_user_id: uuid.UUID | None = None
        if current_user.role == UserRole.DEVELOPER:
            owner_id = current_user.id
        elif current_user.role == UserRole.VIEWER:
            viewer_user_id = current_user.id

        return self._schedule_repo.list_schedules(
            limit=limit,
            offset=offset,
            job_id=job_id,
            status=status,
            schedule_type=schedule_type,
            is_active=is_active,
            owner_id=owner_id,
            viewer_user_id=viewer_user_id,
        )

    def update_schedule(
        self,
        schedule_id: uuid.UUID,
        payload: ScheduleUpdate,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Schedule:
        schedule = self._get_schedule_or_404(schedule_id)
        job = self._get_job_or_404(schedule.job_id)
        self._ensure_can_manage_job(
            job,
            current_user=current_user,
            operation="schedule.update",
            client_context=client_context,
        )

        raw_updates = payload.model_dump(exclude_unset=True)
        if not raw_updates:
            return schedule

        updates: dict[str, Any] = {}
        new_timezone = raw_updates.get("timezone", schedule.timezone)
        if "timezone" in raw_updates and raw_updates["timezone"] is not None:
            updates["timezone"] = raw_updates["timezone"]

        if "priority" in raw_updates or "priority_level" in raw_updates:
            updates["priority"] = _resolve_priority(
                priority=raw_updates.get("priority"),
                priority_level=raw_updates.get("priority_level"),
                fallback=schedule.priority,
            )

        if "misfire_policy" in raw_updates and raw_updates["misfire_policy"] is not None:
            updates["misfire_policy"] = raw_updates["misfire_policy"]
        if (
            "misfire_grace_seconds" in raw_updates
            and raw_updates["misfire_grace_seconds"] is not None
        ):
            updates["misfire_grace_seconds"] = raw_updates["misfire_grace_seconds"]

        now = datetime.now(UTC)
        new_cron = raw_updates.get("cron_expression", schedule.cron_expression)
        new_run_at = raw_updates.get("run_at", schedule.run_at)

        if schedule.schedule_type == ScheduleType.CRON and (
            "cron_expression" in raw_updates or "timezone" in raw_updates
        ):
            if not new_cron:
                raise ValidationAppError("cron_expression cannot be cleared on a cron schedule.")
            try:
                validated_cron = validate_cron_expression(new_cron, new_timezone)
            except (InvalidCronError, InvalidTimezoneError) as exc:
                raise ValidationAppError(str(exc)) from exc
            updates["cron_expression"] = validated_cron
            updates["last_error"] = None
            if schedule.status == ScheduleStatus.ACTIVE and schedule.is_active:
                updates["next_run_at"] = compute_next_cron_run(validated_cron, new_timezone, now)

        elif schedule.schedule_type == ScheduleType.ONCE and (
            "run_at" in raw_updates or "timezone" in raw_updates
        ):
            if new_run_at is None:
                raise ValidationAppError("run_at cannot be cleared on a one-time schedule.")
            utc_run_at = ensure_utc(new_run_at, default_tz=new_timezone)
            updates["run_at"] = utc_run_at
            if schedule.status == ScheduleStatus.ACTIVE and schedule.is_active:
                updates["next_run_at"] = utc_run_at

        updated = self._schedule_repo.update(schedule, updates)
        self._audit.record(
            action="schedule.updated",
            resource_type="schedule",
            resource_id=updated.id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"updated_fields": sorted(updates.keys())},
        )
        return updated

    def delete_schedule(
        self,
        schedule_id: uuid.UUID,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> None:
        schedule = self._get_schedule_or_404(schedule_id)
        job = self._get_job_or_404(schedule.job_id)
        self._ensure_can_manage_job(
            job,
            current_user=current_user,
            operation="schedule.delete",
            client_context=client_context,
        )
        self._schedule_repo.delete(schedule)
        self._audit.record(
            action="schedule.deleted",
            resource_type="schedule",
            resource_id=schedule_id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
        )

    def transition_lifecycle(
        self,
        schedule_id: uuid.UUID,
        *,
        action: str,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Schedule:
        """Execute enable, disable, pause, or resume lifecycle transitions."""
        schedule = self._get_schedule_or_404(schedule_id)
        job = self._get_job_or_404(schedule.job_id)
        self._ensure_can_manage_job(
            job,
            current_user=current_user,
            operation=f"schedule.{action}",
            client_context=client_context,
        )

        now = datetime.now(UTC)
        updates: dict[str, Any] = {}

        if action == "pause":
            updates = {"status": ScheduleStatus.PAUSED, "is_active": False}
        elif action == "disable":
            updates = {"status": ScheduleStatus.DISABLED, "is_active": False, "next_run_at": None}
        elif action in {"enable", "resume"}:
            if (
                schedule.status == ScheduleStatus.COMPLETED
                and schedule.schedule_type != ScheduleType.CRON
            ):
                raise ConflictError("Completed one-time or immediate schedules cannot be resumed.")
            next_run = self._compute_initial_next_run(
                schedule_type=schedule.schedule_type,
                cron_expression=schedule.cron_expression,
                run_at=schedule.run_at,
                timezone_name=schedule.timezone,
                now_utc=now,
            )
            updates = {
                "status": ScheduleStatus.ACTIVE,
                "is_active": True,
                "next_run_at": next_run,
                "last_error": None,
            }
        else:
            raise ValidationAppError(f"Unsupported schedule lifecycle action '{action}'.")

        updated = self._schedule_repo.update(schedule, updates)
        self._audit.record(
            action=f"schedule.{action}",
            resource_type="schedule",
            resource_id=updated.id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"new_status": updated.status.value},
        )
        return updated

    def trigger_job_immediately(
        self,
        job_id: uuid.UUID,
        payload: TriggerJobRequest | None,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> JobRun:
        """Create an immediate PENDING JobRun for the given active job."""
        job = self._get_job_or_404(job_id)
        self._ensure_can_manage_job(
            job,
            current_user=current_user,
            operation="job.trigger",
            client_context=client_context,
        )

        if not job.is_enabled or job.status != JobStatus.ACTIVE:
            raise ConflictError("Cannot trigger a disabled or non-active job.")

        req = payload or TriggerJobRequest()
        idempotency_key = req.idempotency_key or build_immediate_occurrence_id(job.id)
        if self._run_repo.get_by_idempotency_key(idempotency_key) is not None:
            raise ConflictError(f"A job run with idempotency_key '{idempotency_key}' exists.")

        priority = _resolve_priority(
            priority=req.priority,
            priority_level=req.priority_level,
            fallback=job.priority,
        )
        now = datetime.now(UTC)
        run = self._run_repo.create(
            {
                "job_id": job.id,
                "schedule_id": None,
                "status": RunStatus.PENDING,
                "attempt": 1,
                "priority": priority,
                "occurrence_id": idempotency_key,
                "idempotency_key": idempotency_key,
                "scheduled_for": now,
            },
            enqueue_outbox=True,
        )
        self._audit.record(
            action="job.triggered",
            resource_type="job_run",
            resource_id=run.id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"job_id": str(job.id), "priority": run.priority},
        )
        return run

    def get_job_run(
        self,
        run_id: uuid.UUID,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> JobRun:
        run = self._run_repo.get_by_id(run_id)
        if run is None:
            raise NotFoundError("JobRun", run_id)
        job = self._get_job_or_404(run.job_id)
        self._ensure_can_read_job(
            job,
            current_user=current_user,
            resource_type="job_run",
            resource_id=run.id,
            client_context=client_context,
        )
        return run

    def list_job_runs(
        self,
        *,
        current_user: User,
        limit: int,
        offset: int,
        job_id: uuid.UUID | None = None,
        schedule_id: uuid.UUID | None = None,
        status: RunStatus | None = None,
    ) -> tuple[list[JobRun], int]:
        owner_id: uuid.UUID | None = None
        viewer_user_id: uuid.UUID | None = None
        if current_user.role == UserRole.DEVELOPER:
            owner_id = current_user.id
        elif current_user.role == UserRole.VIEWER:
            viewer_user_id = current_user.id

        return self._run_repo.list_runs(
            limit=limit,
            offset=offset,
            job_id=job_id,
            schedule_id=schedule_id,
            status=status,
            owner_id=owner_id,
            viewer_user_id=viewer_user_id,
        )

    def _compute_initial_next_run(
        self,
        *,
        schedule_type: ScheduleType,
        cron_expression: str | None,
        run_at: datetime | None,
        timezone_name: str,
        now_utc: datetime,
    ) -> datetime:
        if schedule_type == ScheduleType.IMMEDIATE:
            return now_utc
        if schedule_type == ScheduleType.ONCE:
            if run_at is None:
                raise ValidationAppError("run_at is required for one-time schedules.")
            return ensure_utc(run_at, default_tz=timezone_name)
        if not cron_expression:
            raise ValidationAppError("cron_expression is required for cron schedules.")
        try:
            return compute_next_cron_run(cron_expression, timezone_name, now_utc)
        except (InvalidCronError, InvalidTimezoneError) as exc:
            raise ValidationAppError(str(exc)) from exc

    def _get_job_or_404(self, job_id: uuid.UUID) -> Job:
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise NotFoundError("Job", job_id)
        return job

    def _get_schedule_or_404(self, schedule_id: uuid.UUID) -> Schedule:
        schedule = self._schedule_repo.get_by_id(schedule_id)
        if schedule is None:
            raise NotFoundError("Schedule", schedule_id)
        return schedule

    def _ensure_can_read_job(
        self,
        job: Job,
        *,
        current_user: User,
        resource_type: str,
        resource_id: uuid.UUID,
        client_context: ClientContext | None,
    ) -> None:
        if current_user.role == UserRole.ADMIN or job.owner_id == current_user.id:
            return
        if current_user.role == UserRole.VIEWER and self._job_repo.has_viewer_access(
            job.id, current_user.id
        ):
            return
        self._audit.record(
            action=f"{resource_type}.access.denied",
            resource_type=resource_type,
            resource_id=resource_id,
            actor_user_id=current_user.id,
            status=AuditStatus.DENIED,
            client_context=client_context,
            details={"operation": "read", "role": current_user.role.value},
        )
        raise ForbiddenError(f"You do not have permission to access this {resource_type}.")

    def _ensure_can_manage_job(
        self,
        job: Job,
        *,
        current_user: User,
        operation: str,
        client_context: ClientContext | None,
    ) -> None:
        if current_user.role == UserRole.ADMIN:
            return
        if current_user.role == UserRole.DEVELOPER and job.owner_id == current_user.id:
            return
        self._audit.record(
            action="schedule.access.denied",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=current_user.id,
            status=AuditStatus.DENIED,
            client_context=client_context,
            details={"operation": operation, "role": current_user.role.value},
        )
        raise ForbiddenError("You do not have permission to manage schedules for this job.")
