# ==============================================================================
# Stage 1: Builder — install dependencies into an isolated virtual environment
# ==============================================================================
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt

# ==============================================================================
# Stage 2: Runtime — minimal non-root image without build caches or pip extras
# ==============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Create non-root system user and group
RUN groupadd --system --gid 10001 jobflow \
    && useradd --system --uid 10001 --gid jobflow --create-home --shell /usr/sbin/nologin jobflow

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=jobflow:jobflow alembic.ini ./
COPY --chown=jobflow:jobflow alembic ./alembic
COPY --chown=jobflow:jobflow app ./app
COPY --chown=jobflow:jobflow entrypoint.sh ./entrypoint.sh

RUN chmod +x /app/entrypoint.sh

USER jobflow

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)" || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
