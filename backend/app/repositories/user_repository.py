"""Data access repository for User accounts."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import UserRole
from app.models.user import User


class UserRepository:
    """Encapsulates persistence operations for the User model."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create(
        self,
        *,
        email: str,
        full_name: str,
        password_hash: str,
        role: UserRole,
    ) -> User:
        user = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=password_hash,
            role=role,
        )
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user

    def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self._db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email.lower())
        return self._db.scalar(stmt)

    def update_login_metadata(
        self,
        user: User,
        *,
        last_login_at: datetime,
        new_password_hash: str | None = None,
    ) -> User:
        user.last_login_at = last_login_at
        if new_password_hash is not None:
            user.password_hash = new_password_hash
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return user
