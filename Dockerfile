# ── Stage 1: build the Vue SPA ────────────────────────────────────────────────
FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Stage 2: Python runtime ───────────────────────────────────────────────────
FROM python:3.12-slim AS runtime
WORKDIR /app

# Install the backend first so source edits don't bust the dependency layer.
COPY pyproject.toml ./
COPY knights/ ./knights/
# Editable install keeps knights/ at /app so the app finds /app/frontend/dist
# (the SPA path is resolved relative to the source tree, not site-packages).
RUN pip install --no-cache-dir -e .

COPY --from=frontend /build/dist ./frontend/dist

# Run as a non-root user; /data holds settings, secrets, the SQLite DB, uploads.
RUN useradd --create-home knights && mkdir -p /data && chown knights:knights /data
USER knights
VOLUME /data

# 0.0.0.0 is required to reach the server from outside the container.
# Knights has no auth — publish the port to loopback only:
#   docker run -p 127.0.0.1:7777:7777 ...
ENV KNIGHTS_HOST=0.0.0.0 \
    KNIGHTS_PORT=7777 \
    KNIGHTS_DATA=/data

EXPOSE 7777
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7777/api/v1/models', timeout=4)"

CMD ["python", "-m", "knights.main"]
