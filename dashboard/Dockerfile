# The Command Center's image for the cluster (step 12.8, ADR 0041). Build from dashboard/:
#   docker build -t opspilot/dashboard:dev .
# Three stages: Node turns the TypeScript into plain files → Python + the locked packages (as the Chaos API's,
# chaos/Dockerfile) → a small run image with only the files and the server that hands them out. No Node in it.

# ── 1. page: the files a browser loads ──────────────────────────────────────────────────────────────────────────────
# Once, on the building machine's own chip: HTML, CSS and JavaScript are the same for every chip
FROM --platform=$BUILDPLATFORM node:22.24.0-bookworm-slim AS page
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html vite.config.ts ./
COPY src/ ./src/
COPY public/ ./public/
# The live page: no VITE_REPLAY, and no VITE_GATEWAY_URL either, so it asks its own address for its data. Types and tests
# are checked in CI (ci-dashboard), not here.
RUN npx vite build

# ── 2. python: the interpreter and the locked packages ──────────────────────────────────────────────────────────────
FROM ubuntu:24.04 AS python
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=manual
WORKDIR /src
# Without the interpreter's own pip: nothing here runs it, and its vendored copies of old libraries fail Trivy (PR #106)
RUN uv python install 3.11.18 \
 && cd /opt/python/cpython-3.11.18-* \
 && rm -rf lib/python3.11/site-packages/pip lib/python3.11/site-packages/pip-*.dist-info lib/python3.11/ensurepip/_bundled bin/pip* \
 && test -z "$(find . -maxdepth 4 -path '*site-packages/pip*')"
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --locked --no-default-groups --python 3.11.18

# ── 3. run: what actually ships ─────────────────────────────────────────────────────────────────────────────────────
FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/HARITH935/OpsPilot" \
      org.opencontainers.image.title="opspilot-dashboard" \
      org.opencontainers.image.description="OpsPilot Command Center: the built page and the small server that hands it out"
# Ubuntu's security fixes since the base image was made, then the user it runs as (no password, shell or home)
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 opspilot \
 && useradd --system --uid 10001 --gid opspilot --no-create-home --shell /usr/sbin/nologin opspilot
COPY --from=python /opt/python /opt/python
COPY --from=python /opt/venv /opt/venv
WORKDIR /srv
COPY server/main.py server/headers.json ./
COPY --from=page /src/dist ./page/
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
EXPOSE 9300
# Python itself is process 1, so Kubernetes' "please stop" (SIGTERM) reaches uvicorn
ENTRYPOINT ["python", "main.py"]
