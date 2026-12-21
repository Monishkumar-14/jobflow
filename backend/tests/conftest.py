"""Pytest fixtures providing an isolated test database, TestClient, and auth helpers."""

import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.rate_limit import auth_rate_limiter
from app.core.security import create_access_token, hash_password
from app.db.session import get_db
from app.main import create_app
from app.models import Base, User, UserRole


def _build_test_engine(db_url: str) -> Engine:
    if db_url.startswith("sqlite"):
        engine = create_engine(
            db_url,
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fks(dbapi_connection: Any, _: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_engine(db_url, pool_pre_ping=True, future=True)


@pytest.fixture()
def test_db_url(tmp_path: Path) -> str:
    """Use TEST_DATABASE_URL (e.g. PostgreSQL in CI) or an isolated temp SQLite DB."""
    return os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test_jobflow.db'}"


@pytest.fixture()
def db_engine(test_db_url: str) -> Generator[Engine, None, None]:
    """Create a fresh isolated schema for each test and tear it down afterward."""
    engine = _build_test_engine(test_db_url)
    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    """Yield a SQLAlchemy session bound to the isolated test engine."""
    testing_session_local = sessionmaker(
        bind=db_engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    session = testing_session_local()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the isolated test database session."""
    auth_rate_limiter.reset()
    monkeypatch.setenv("ENVIRONMENT", "testing")
    monkeypatch.setenv("LOG_FORMAT", "text")
    monkeypatch.setenv("JWT_SECRET_KEY", "unit-test-only-signing-key-at-least-32-chars")
    monkeypatch.setenv("AUTH_RATE_LIMIT_MAX_ATTEMPTS", "50")
    get_settings.cache_clear()

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    auth_rate_limiter.reset()
    get_settings.cache_clear()


@pytest.fixture()
def make_user(db_session: Session):
    """Factory fixture creating persisted users with Argon2id password hashes."""

    def _create(
        email: str,
        *,
        full_name: str = "Test User",
        password: str = "StrongPass123",
        role: UserRole = UserRole.DEVELOPER,
        is_active: bool = True,
    ) -> User:
        user = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=hash_password(password),
            role=role,
            is_active=is_active,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return _create


@pytest.fixture()
def auth_headers():
    """Helper producing Bearer Authorization headers for a given User."""

    def _headers(user: User) -> dict[str, str]:
        token, _, _ = create_access_token(user_id=user.id, role=user.role)
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture()
def dev_user(make_user) -> User:
    """Default active developer user for job CRUD tests."""
    return make_user("dev@jobflow.local", full_name="Default Dev", role=UserRole.DEVELOPER)


@pytest.fixture()
def dev_headers(dev_user: User, auth_headers) -> dict[str, str]:
    """Authorization headers for the default developer user."""
    return auth_headers(dev_user)
