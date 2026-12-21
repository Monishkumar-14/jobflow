"""Environment-based application settings powered by Pydantic Settings."""

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})
_INSECURE_SECRET_MARKERS = ("change_me", "secret", "placeholder", "example")


class Settings(BaseSettings):
    """Centralized configuration loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "JobFlow"
    app_version: str = "1.0.0"
    environment: Literal["development", "testing", "staging", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    # Server & CORS
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Database (required via env in real deployments; no hardcoded credentials)
    database_url: str = Field(
        default="sqlite:///./jobflow_dev.db",
        description="SQLAlchemy database URL (PostgreSQL in Docker/production).",
    )
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout: int = Field(default=30, ge=1, le=120)
    db_echo: bool = False

    # Redis (reserved for Phase 3/4 scheduling and distributed workers)
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        description="Redis connection URL for broker/coordination in upcoming phases.",
    )

    # Authentication & JWT
    # Ephemeral CSPRNG default avoids hardcoded secrets in local dev/test;
    # staging/production strictly enforce an explicit JWT_SECRET_KEY env var.
    jwt_secret_key: str = Field(
        default_factory=lambda: secrets.token_urlsafe(48),
        description="Signing secret for JWT access and refresh tokens.",
    )
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    jwt_refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    # Auth rate limiting (in-memory sliding window; Redis-backed in Phase 4/8)
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_max_attempts: int = Field(default=10, ge=1, le=1000)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)

    # Custom Scheduling Engine (Phase 3)
    scheduler_poll_interval_seconds: float = Field(default=5.0, ge=0.1, le=3600.0)
    scheduler_batch_size: int = Field(default=50, ge=1, le=500)
    scheduler_misfire_grace_seconds: int = Field(default=60, ge=0, le=86_400)
    scheduler_max_catchup_runs: int = Field(default=10, ge=1, le=100)
    scheduler_instance_id: str = Field(
        default_factory=lambda: f"scheduler-{secrets.token_hex(4)}",
        description="Identifier logged by this scheduler instance for multi-replica tracing.",
    )
    outbox_dispatch_enabled: bool = Field(
        default=True,
        description="When True, scheduler flushes pending outbox events to Celery/Redis.",
    )
    outbox_batch_size: int = Field(default=100, ge=1, le=1000)

    # Distributed Workers & Celery (Phase 4)
    celery_broker_url: str | None = Field(
        default=None,
        description="Overrides REDIS_URL as Celery broker when provided.",
    )
    celery_result_backend: str | None = Field(
        default=None,
        description="Overrides REDIS_URL as Celery result backend when provided.",
    )
    celery_task_soft_time_limit_seconds: int = Field(default=300, ge=5, le=86_400)
    worker_name: str = Field(
        default_factory=lambda: f"worker-{secrets.token_hex(4)}",
        description="Unique worker identifier registered in the workers table.",
    )
    worker_concurrency: int = Field(default=2, ge=1, le=64)
    worker_heartbeat_interval_seconds: float = Field(default=10.0, ge=0.5, le=300.0)
    worker_queues: str = Field(default="critical,high,medium,low")

    # Fault Tolerance & Recovery (Phase 6)
    retry_base_delay_seconds: float = Field(default=5.0, ge=0.1, le=3600.0)
    retry_max_delay_seconds: float = Field(default=300.0, ge=1.0, le=86_400.0)
    retry_backoff_multiplier: float = Field(default=2.0, ge=1.0, le=10.0)
    retry_jitter_ratio: float = Field(default=0.2, ge=0.0, le=1.0)
    worker_heartbeat_timeout_seconds: float = Field(default=30.0, ge=1.0, le=3600.0)
    job_lease_duration_seconds: float = Field(default=60.0, ge=5.0, le=86_400.0)
    recovery_enabled: bool = True

    # Real-time Monitoring & Observability (Phase 8)
    sse_poll_interval_seconds: float = Field(default=2.0, ge=0.1, le=30.0)
    metrics_enabled: bool = True
    metrics_bearer_token: str | None = Field(
        default=None,
        description="Optional bearer token required to scrape /metrics when set.",
    )
    readiness_check_redis: bool = False

    @property
    def effective_broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def effective_result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                import json

                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return value

    @field_validator("jwt_algorithm")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        if value not in _ALLOWED_JWT_ALGORITHMS:
            allowed = ", ".join(sorted(_ALLOWED_JWT_ALGORITHMS))
            raise ValueError(f"jwt_algorithm must be one of: {allowed}.")
        return value

    @model_validator(mode="after")
    def validate_jwt_secret_for_environment(self) -> "Settings":
        if self.environment in {"staging", "production"}:
            lowered = self.jwt_secret_key.lower()
            if "jwt_secret_key" not in self.model_fields_set:
                raise ValueError(
                    "JWT_SECRET_KEY environment variable must be set in staging/production."
                )
            if len(self.jwt_secret_key) < 32 or any(
                marker in lowered for marker in _INSECURE_SECRET_MARKERS
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be at least 32 characters and not use a placeholder value."
                )
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
