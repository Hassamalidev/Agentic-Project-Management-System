# The API image, at the repository root because that is where every platform
# looks first.
#
# It lived in backend/ and was correct there: the context was small and the
# COPY paths were short. It cost two failed Render builds. Render's Docker
# runtime reads ./Dockerfile with the repository as the build context, and
# nothing in a "no such file or directory" error tells you the file exists one
# directory down. Railway, Fly and DigitalOcean's App Platform default the same
# way. Making the repository match the default is cheaper than remembering to
# retype two settings in a dashboard every time the service is recreated.
#
# The alternative is Render's native Python runtime, declared in render.yaml,
# which skips Docker entirely and is what a Blueprint deploy uses. Both work;
# this file is for the Docker path.
#
# The build context is now the whole repository, so .dockerignore at the root is
# load-bearing rather than tidiness: without it, frontend/node_modules is
# uploaded to the daemon on every build.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies are installed before the source is copied so that editing code
# does not invalidate the (slow) dependency layer.
COPY backend/pyproject.toml ./
RUN pip install --no-cache-dir -e . && rm -rf /root/.cache

# Only the backend. The SPA is built and served by Vercel, and copying it here
# would put a second copy of the frontend inside a 512 MB instance for nothing.
COPY backend/ ./

# Run as a non-root user. Nothing here needs write access to the filesystem,
# and on Render's free tier the filesystem is ephemeral anyway, so anything
# written would vanish on the next deploy.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Render injects $PORT. Migrations and seeding run at start, not at build:
# the build step has no database access. Seeding is idempotent.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli.manage seed && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
