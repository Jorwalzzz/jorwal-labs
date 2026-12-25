# syntax=docker/dockerfile:1

# -----------------------------------------------------------------------------
# Stage 1: Build virtual environment with dependencies
# -----------------------------------------------------------------------------
FROM python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS builder

WORKDIR /build

# Install build prerequisites for C-extensions/wheels
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy pinned uv binary for fast deterministic dependency installation
COPY --from=ghcr.io/astral-sh/uv:0.12.13@sha256:b485bd65cc2cf1c9a93b3554012c9c3778cf7b1b5fd3d3096ce9e1226c97e1e6 /uv /usr/local/bin/uv

# Create virtualenv to isolate installed packages
RUN uv venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install locked package dependencies from uv.lock first for reproducible caching
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/

RUN uv export --frozen --no-dev --no-emit-project -o /tmp/requirements.txt && \
    uv pip install --no-cache -r /tmp/requirements.txt && \
    uv pip install --no-cache --no-deps . && \
    rm -f /tmp/requirements.txt

# -----------------------------------------------------------------------------
# Stage 2: Minimal runtime image
# -----------------------------------------------------------------------------
FROM python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS runner

# Install runtime system libraries required by RDKit, Matplotlib, and healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libxrender1 \
    libxext6 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder stage
COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

# Create non-root unprivileged service user and writable runtime directories without chown -R
RUN groupadd -g 10001 appuser && \
    useradd -u 10001 -g appuser -d /home/appuser -m -s /bin/bash appuser && \
    mkdir -p /app/results/runs /app/data/pdbs && \
    chown appuser:appuser /app /app/results /app/results/runs /app/data /app/data/pdbs

WORKDIR /app

# Copy application repository files directly with appuser ownership
COPY --chown=appuser:appuser . .

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://127.0.0.1:8000/api/health || exit 1

CMD ["python", "serve_cockpit.py", "--host", "0.0.0.0", "--port", "8000"]
