#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "Running Alembic database migrations..."
    alembic upgrade head
fi

# Allow non-API services (e.g. scheduler) to reuse the same image via custom command args.
if [ "$#" -gt 0 ]; then
    exec "$@"
fi

if [ "${UVICORN_RELOAD:-false}" = "true" ]; then
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --reload
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
