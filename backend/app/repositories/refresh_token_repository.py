"""Data access repository for RefreshToken persistence and revocation."""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.refresh_token import RefreshToken


class RefreshTokenRepository:
    """Encapsulates persistence operations for hashed refresh tokens."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        user_id: uuid.UUID,
        jti: str,
        token_hash: str,
        expires_at: datetime,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> RefreshToken:
        record = RefreshToken(
            user_id=user_id,
            jti=jti,
            token_hash=token_hash,
            expires_at=expires_at,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self._db.add(record)
        self._db.commit()
        self._db.refresh(record)
        return record

    def get_by_hash(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return self._db.scalar(stmt)

    def revoke(
        self,
        record: RefreshToken,
        *,
        revoked_at: datetime,
        replaced_by_jti: str | None = None,
    ) -> None:
        record.revoked_at = revoked_at
        if replaced_by_jti is not None:
            record.replaced_by_jti = replaced_by_jti
        self._db.add(record)
        self._db.commit()

    def revoke_all_for_user(self, user_id: uuid.UUID, *, revoked_at: datetime) -> int:
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
        result = self._db.execute(stmt)
        self._db.commit()
        return int(result.rowcount or 0)
