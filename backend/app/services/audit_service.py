"""Service recording security-relevant and state-changing audit events."""

import logging
import uuid
from dataclasses import dataclass
from typing import Any

from app.core.logging import request_id_ctx
from app.models.enums import AuditStatus
from app.repositories.audit_log_repository import AuditLogRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ClientContext:
    """Request metadata captured for audit logs and refresh-token sessions."""

    ip_address: str | None = None
    user_agent: str | None = None


class AuditService:
    """Writes structured audit log entries while never storing secrets or credentials."""

    def __init__(self, repository: AuditLogRepository) -> None:
        self._repository = repository

    def record(
        self,
        *,
        action: str,
        resource_type: str,
        status: AuditStatus = AuditStatus.SUCCESS,
        actor_user_id: uuid.UUID | None = None,
        resource_id: str | uuid.UUID | None = None,
        client_context: ClientContext | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        ctx = client_context or ClientContext()
        res_id_str = str(resource_id) if resource_id is not None else None
        self._repository.create(
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=res_id_str,
            status=status,
            ip_address=ctx.ip_address,
            user_agent=ctx.user_agent,
            request_id=request_id_ctx.get(),
            details=details or {},
        )
        logger.info(
            "Audit event recorded",
            extra={
                "audit_action": action,
                "resource_type": resource_type,
                "resource_id": res_id_str,
                "audit_status": status.value,
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
            },
        )
