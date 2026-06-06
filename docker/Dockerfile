# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Stage: web — build the Vite SPA
# ---------------------------------------------------------------------------
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --legacy-peer-deps
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Stage: app — production image
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS app

# Create non-root user
RUN groupadd --gid 10001 appuser && \
    useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin appuser

# Install system deps
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg curl && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy backend source and install the package (non-editable)
# This installs `framewise` into site-packages so `python -m framewise.worker`
# and `uvicorn framewise.api.app:create_app --factory` work from any CWD.
COPY backend/ backend/
RUN pip install --no-cache-dir ./backend

# Determine where site-packages landed so we can place frontend/dist at the
# path that framewise/api/app.py expects:
#   dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
# __file__ = <site-packages>/framewise/api/app.py
# parents[3] = <python-prefix>/lib/python3.12  (one level above site-packages)
#
# We copy dist there so the installed package finds it at runtime.
COPY --from=web /web/dist /usr/local/lib/python3.12/frontend/dist

# Runtime environment
ENV FRAMEWISE_DATA_DIR=/data \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TMPDIR=/tmp \
    MPLCONFIGDIR=/tmp

# Migrate-on-start: run alembic upgrade head, then exec the given command.
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh
WORKDIR /app/backend
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

# /data is the runtime data volume. Make it sticky world-writable (like /tmp) so
# the entrypoint's `alembic upgrade head` can create framewise.db as the non-root
# appuser whether /data is a fresh named volume (compose) or a --tmpfs mount
# (docker_smoke) — a bind/tmpfs mount inherits this mode, root-owned but writable.
RUN mkdir -p /data && chmod 1777 /data
USER appuser
EXPOSE 8000
CMD ["uvicorn", "framewise.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
