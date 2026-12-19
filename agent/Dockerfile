# The agent's image (step 9.1, ADR 0024). Build from agent/:
#   docker build -t opspilot/agent:dev .
# Two stages, as the detector's (ml/anomaly-detector/Dockerfile, which explains each choice at length): Python + the
# locked packages → a small run image with only those. Ubuntu 24.04, Python from uv, exactly the versions in uv.lock.

# ── 1. python: the interpreter and the locked packages ──────────────────────────────────────────────────────────────
# On the target chip (not $BUILDPLATFORM): confluent-kafka and psycopg's binary part are compiled code, one per chip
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
# The certificates of the public CAs, for HTTPS to GitHub (9.2) and later Gemini and Langfuse. Only their bundle goes to
# the run image (below): the package itself would bring the openssl program along.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
# Only the app's own dependencies: no pytest / ruff (the dev group). --locked: refused if uv.lock is out of date.
RUN uv sync --locked --no-default-groups --python 3.11.18

# ── 2. run: what actually ships ─────────────────────────────────────────────────────────────────────────────────────
FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/HARITH935/OpsPilot" \
      org.opencontainers.image.title="opspilot-agent" \
      org.opencontainers.image.description="OpsPilot agent: investigates each AnomalyDetected (LangGraph, Postgres checkpoints, MCP tools)"
# Ubuntu's security fixes since the base image was made, then the user it runs as (no password, shell or home)
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 opspilot \
 && useradd --system --uid 10001 --gid opspilot --no-create-home --shell /usr/sbin/nologin opspilot
COPY --from=python /opt/python /opt/python
COPY --from=python /opt/venv /opt/venv
# Where this Python's OpenSSL looks for trusted CAs by default (ssl.get_default_verify_paths()): the tool servers run
# as child processes with a trimmed environment, so SSL_CERT_FILE could not reach them; the default path always does
COPY --from=python /etc/ssl/certs/ca-certificates.crt /etc/ssl/cert.pem
WORKDIR /srv
COPY app/ ./app/
COPY mcp_servers/ ./mcp_servers/
# The executor (10.3, ADR 0032): the same image, started as python -m executor.main in its own pod
COPY executor/ ./executor/
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LANGSMITH_TRACING=false
# LANGSMITH_TRACING=false: LangGraph brings LangSmith (LangChain's tracing service) along; it is off unless switched
# on, and this says so where anyone reading the image can see it. Tracing goes to Langfuse instead (9.5).
USER 10001:10001
EXPOSE 9000
ENTRYPOINT ["python", "-m", "app.main"]
