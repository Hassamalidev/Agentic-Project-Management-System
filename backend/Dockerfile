# Render can build from this, or use its native Python runtime with the
# buildCommand in render.yaml. The image is here so the same thing runs locally.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies are installed before the source is copied so that editing code
# does not invalidate the (slow) dependency layer.
COPY pyproject.toml ./
RUN pip install --no-cache-dir -e . && rm -rf /root/.cache

COPY . .

# Run as a non-root user. Nothing here needs write access to the filesystem -
# and on Render's free tier the filesystem is ephemeral anyway, so anything
# written would vanish on the next deploy.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Render injects $PORT. Migrations and seeding run at start, not at build:
# the build step has no database access.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli.manage seed && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
