# The Chaos API's image (step 12.7, ADR 0040). Build from chaos/:
#   docker build -t opspilot/chaos-api:dev .
# Two stages, as the agent's (agent/Dockerfile, which explains each choice at length): Python + the locked packages →
# a small run image with only those. Ubuntu 24.04, Python from uv, exactly the versions in uv.lock.

# ── 1. python: the interpreter and the locked packages ──────────────────────────────────────────────────────────────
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
COPY pyproject.toml uv.lock ./
# The runner's own packages and the web server (the group "serve"); no pytest / ruff (the group "dev")
RUN uv sync --locked --no-default-groups --group serve --python 3.11.18

# ── 2. run: what actually ships ─────────────────────────────────────────────────────────────────────────────────────
FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/HARITH935/OpsPilot" \
      org.opencontainers.image.title="opspilot-chaos-api" \
      org.opencontainers.image.description="OpsPilot Chaos API: breaks the shop with one public scenario at a time, and always repairs it"
# Ubuntu's security fixes since the base image was made, then the user it runs as (no password, shell or home)
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 opspilot \
 && useradd --system --uid 10001 --gid opspilot --no-create-home --shell /usr/sbin/nologin opspilot
COPY --from=python /opt/python /opt/python
COPY --from=python /opt/venv /opt/venv
WORKDIR /srv
COPY opspilot_chaos/ ./opspilot_chaos/
COPY scenarios/ ./scenarios/
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
EXPOSE 9200
# Python itself is process 1, so Kubernetes' "please stop" (SIGTERM) reaches uvicorn, and a fault that is in goes out
ENTRYPOINT ["python", "-m", "opspilot_chaos.api"]
