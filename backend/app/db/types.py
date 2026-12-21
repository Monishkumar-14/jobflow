"""Dialect-portable SQLAlchemy column types.

Uses native PostgreSQL JSONB in production/Docker and standard JSON on SQLite for fast local tests.
"""

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

JSONType = JSON().with_variant(JSONB(), "postgresql")
