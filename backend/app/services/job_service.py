"""Business logic service for managing Job definitions with RBAC and audit logging."""

import logging
import uuid

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models.enums import AuditStatus, JobStatus, JobType, UserRole
from app.models.job import Job
from app.models.user import User
from app.repositories.job_repository import JobRepository
from app.schemas.job import JobCreate, JobUpdate
from app.services.audit_service import AuditService, ClientContext

logger = logging.getLogger(__name__)


class JobService:
    """Orchestrates validation, authorization, conflict checks, and persistence for Jobs."""

    def __init__(self, repository: JobRepository, audit_service: AuditService) -> None:
        self._repository = repository
        self._audit = audit_service

    def create_job(
        self,
        payload: JobCreate,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Job:
        if current_user.role not in {UserRole.ADMIN, UserRole.DEVELOPER}:
            self._audit.record(
                action="job.create",
                resource_type="job",
                actor_user_id=current_user.id,
                status=AuditStatus.DENIED,
                client_context=client_context,
                details={"reason": "insufficient_role", "role": current_user.role.value},
            )
            raise ForbiddenError("Viewers are not permitted to create jobs.")

        if self._repository.get_by_name_for_owner(current_user.id, payload.name) is not None:
            raise ConflictError(f"You already have a job named '{payload.name}'.")

        if payload.idempotency_key is not None:
            existing = self._repository.get_by_idempotency_key(payload.idempotency_key)
            if existing is not None:
                raise ConflictError(
                    f"A job with idempotency_key '{payload.idempotency_key}' already exists."
                )

        data = payload.model_dump()
        data["owner_id"] = current_user.id
        job = self._repository.create(data)

        self._audit.record(
            action="job.created",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"job_name": job.name, "job_type": job.job_type.value},
        )
        logger.info(
            "Job created",
            extra={
                "job_id": str(job.id),
                "job_name": job.name,
                "job_type": job.job_type.value,
                "owner_id": str(current_user.id),
            },
        )
        return job

    def get_job(
        self,
        job_id: uuid.UUID,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Job:
        job = self._get_or_404(job_id)
        self._ensure_can_read(job, current_user=current_user, client_context=client_context)
        return job

    def list_jobs(
        self,
        *,
        current_user: User,
        limit: int,
        offset: int,
        status: JobStatus | None = None,
        job_type: JobType | None = None,
        is_enabled: bool | None = None,
        search: str | None = None,
    ) -> tuple[list[Job], int]:
        owner_id: uuid.UUID | None = None
        viewer_user_id: uuid.UUID | None = None

        if current_user.role == UserRole.DEVELOPER:
            owner_id = current_user.id
        elif current_user.role == UserRole.VIEWER:
            viewer_user_id = current_user.id

        return self._repository.list_jobs(
            limit=limit,
            offset=offset,
            status=status,
            job_type=job_type,
            is_enabled=is_enabled,
            search=search,
            owner_id=owner_id,
            viewer_user_id=viewer_user_id,
        )

    def update_job(
        self,
        job_id: uuid.UUID,
        payload: JobUpdate,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> Job:
        job = self._get_or_404(job_id)
        self._ensure_can_manage(
            job,
            current_user=current_user,
            action="job.update",
            client_context=client_context,
        )

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            return job

        new_name = updates.get("name")
        if new_name is not None and new_name != job.name:
            existing = self._repository.get_by_name_for_owner(job.owner_id, new_name)
            if existing is not None and existing.id != job.id:
                raise ConflictError(f"A job named '{new_name}' already exists for this owner.")

        new_key = updates.get("idempotency_key")
        if new_key is not None and new_key != job.idempotency_key:
            existing_by_key = self._repository.get_by_idempotency_key(new_key)
            if existing_by_key is not None and existing_by_key.id != job.id:
                raise ConflictError(f"A job with idempotency_key '{new_key}' already exists.")

        updated_job = self._repository.update(job, updates)
        self._audit.record(
            action="job.updated",
            resource_type="job",
            resource_id=updated_job.id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"updated_fields": sorted(updates.keys())},
        )
        logger.info(
            "Job updated",
            extra={"job_id": str(updated_job.id), "updated_fields": sorted(updates.keys())},
        )
        return updated_job

    def delete_job(
        self,
        job_id: uuid.UUID,
        *,
        current_user: User,
        client_context: ClientContext | None = None,
    ) -> None:
        job = self._get_or_404(job_id)
        self._ensure_can_manage(
            job,
            current_user=current_user,
            action="job.delete",
            client_context=client_context,
        )

        job_name = job.name
        self._repository.delete(job)
        self._audit.record(
            action="job.deleted",
            resource_type="job",
            resource_id=job_id,
            actor_user_id=current_user.id,
            status=AuditStatus.SUCCESS,
            client_context=client_context,
            details={"job_name": job_name},
        )
        logger.info("Job deleted", extra={"job_id": str(job_id), "job_name": job_name})

    def _get_or_404(self, job_id: uuid.UUID) -> Job:
        job = self._repository.get_by_id(job_id)
        if job is None:
            raise NotFoundError("Job", job_id)
        return job

    def _ensure_can_read(
        self,
        job: Job,
        *,
        current_user: User,
        client_context: ClientContext | None,
    ) -> None:
        if current_user.role == UserRole.ADMIN:
            return
        if job.owner_id == current_user.id:
            return
        if current_user.role == UserRole.VIEWER and self._repository.has_viewer_access(
            job.id, current_user.id
        ):
            return

        self._audit.record(
            action="job.access.denied",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=current_user.id,
            status=AuditStatus.DENIED,
            client_context=client_context,
            details={"operation": "read", "role": current_user.role.value},
        )
        raise ForbiddenError("You do not have permission to access this job.")

    def _ensure_can_manage(
        self,
        job: Job,
        *,
        current_user: User,
        action: str,
        client_context: ClientContext | None,
    ) -> None:
        if current_user.role == UserRole.ADMIN:
            return
        if current_user.role == UserRole.DEVELOPER and job.owner_id == current_user.id:
            return

        self._audit.record(
            action="job.access.denied",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=current_user.id,
            status=AuditStatus.DENIED,
            client_context=client_context,
            details={"operation": action, "role": current_user.role.value},
        )
        raise ForbiddenError("You do not have permission to modify this job.")
