"""Data access repository for append-only AuditLog records."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.enums import AuditStatus


class AuditLogRepository:
    """Persists audit trail events without mutation or deletion methods."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        actor_user_id: uuid.UUID | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        status: AuditStatus,
        ip_address: str | None,
        user_agent: str | None,
        request_id: str | None,
        details: dict[str, Any],
    ) -> AuditLog:
        entry = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            status=status,
            ip_address=ip_address,
            user_agent=user_agent,
            request_id=request_id,
            details=details,
        )
        self._db.add(entry)
        self._db.commit()
        self._db.refresh(entry)
        return entry
