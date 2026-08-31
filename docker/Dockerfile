# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Stage: web — build the Vite SPA
# ---------------------------------------------------------------------------
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm run build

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
    FRAMEWISE_STATIC_DIR=/usr/local/lib/python3.12/frontend/dist \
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

# ---------------------------------------------------------------------------
# Stage: gpu — stateless remote ML service on a CUDA box (framewise.mlservice)
# Built/run only on an NVIDIA host; the CPU `app` target above is unaffected.
# ---------------------------------------------------------------------------
FROM nvidia/cuda:13.0.3-cudnn-runtime-ubuntu24.04 AS gpu

ARG ONNXRUNTIME_GPU_VERSION=1.29.0

# Ubuntu 24.04 ships Python 3.12 (framewise requires >=3.12).
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3 python3-pip ffmpeg curl ca-certificates zlib1g && \
    rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 mluser && \
    useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin mluser

WORKDIR /app
COPY backend/ backend/
# Install framewise + ml deps, then swap CPU onnxruntime for the GPU build.
# (No torch: the production service serves buffalo_l via ONNX, not AdaFace.)
RUN python3 -m pip install --no-cache-dir --break-system-packages "./backend[ml]" && \
    python3 -m pip uninstall -y --break-system-packages onnxruntime && \
    python3 -m pip install --no-cache-dir --break-system-packages \
        "onnxruntime-gpu==${ONNXRUNTIME_GPU_VERSION}" && \
    python3 -c "import importlib.metadata as m, onnxruntime as ort; expected='${ONNXRUNTIME_GPU_VERSION}'; assert m.version('onnxruntime-gpu') == expected; assert ort.__version__ == expected; assert 'CUDAExecutionProvider' in ort.get_available_providers()"

ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TMPDIR=/tmp \
    MPLCONFIGDIR=/tmp \
    HOME=/home/mluser

# Bake buffalo_l weights into the image (download only — no GPU needed at build).
RUN python3 -c "from insightface.utils import storage; storage.ensure_available('models', 'buffalo_l', root='/home/mluser/.insightface')" && \
    chown -R mluser:mluser /home/mluser/.insightface

WORKDIR /app/backend
USER mluser
EXPOSE 8001
# Stateless: NO alembic entrypoint (unlike the app image) — just serve.
CMD ["python3", "-m", "uvicorn", "framewise.mlservice:create_app", \
     "--factory", "--host", "0.0.0.0", "--port", "8001"]
