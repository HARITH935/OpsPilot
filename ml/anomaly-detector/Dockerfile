# The anomaly detector's image (step 8.4, ADR 0021 decision 9, addendum 7). Build from ml/anomaly-detector/:
#   docker build -t opspilot/anomaly-detector:dev .
# Three stages: Python + the serving packages → the model release, checked → a small run image with only those.
# Ubuntu 24.04, the base of the Java services' images (Temurin "noble"); Python from uv, the same CPython build as on
# the laptop and in CI, and exactly the package versions in uv.lock.

# ── 1. python: the interpreter and the locked packages ──────────────────────────────────────────────────────────────
# On the target chip (not $BUILDPLATFORM): the packages are compiled code, one build per chip (torch, confluent-kafka)
FROM ubuntu:24.04 AS python
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=manual
# UV_COMPILE_BYTECODE: the .pyc files made now, since the running container can't write (read-only root filesystem).
# UV_LINK_MODE=copy: real files in /opt/venv, not links into uv's cache (which stays in this stage).
WORKDIR /src
# Without the interpreter's own pip (and the wheels ensurepip keeps to reinstall it): uv installs the packages, nothing
# here ever runs pip, and pip carries old copies of urllib3 and msgpack inside it, which Trivy flags (5 HIGH, PR #106).
# The last test stops the build if a pip is still there.
RUN uv python install 3.11.18 \
 && cd /opt/python/cpython-3.11.18-* \
 && rm -rf lib/python3.11/site-packages/pip lib/python3.11/site-packages/pip-*.dist-info lib/python3.11/ensurepip/_bundled bin/pip* \
 && test -z "$(find . -maxdepth 4 -path '*site-packages/pip*')"
COPY pyproject.toml uv.lock ./
# Only what serving needs: the main dependencies and the "serve" group. No MLflow (training), no pytest / ruff.
# --locked: refused if uv.lock doesn't match pyproject.toml, so the image never resolves versions of its own.
RUN uv sync --locked --no-default-groups --group serve --python 3.11.18

# ── 2. model: the release, refused unless it is exactly the file that was published ────────────────────────────────
# --checksum: the build stops if GitHub hands out any other file (ADR 0021 addendum 6; the pin is in the README).
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS model
ADD --checksum=sha256:a8620dd72a361d57095ae80d3b5a2eeda8a2e83fff13ee9390476e7cc9595641 \
    https://github.com/HARITH935/OpsPilot/releases/download/model-v2/model-v2.tar /tmp/model-v2.tar
RUN mkdir /models \
 && tar -xf /tmp/model-v2.tar -C /models --no-same-owner \
 && chmod -R a+rX,go-w /models

# ── 3. run: what actually ships ─────────────────────────────────────────────────────────────────────────────────────
FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/HARITH935/OpsPilot" \
      org.opencontainers.image.title="opspilot-anomaly-detector" \
      org.opencontainers.image.description="OpsPilot anomaly detector: LSTM autoencoders on Prometheus, alarms to Kafka"
# Ubuntu's security fixes since the base image was made (Trivy fails CI on known HIGH / CRITICAL holes), then the
# user it runs as: no password, no login shell, no home directory. As in services/Dockerfile.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 opspilot \
 && useradd --system --uid 10001 --gid opspilot --no-create-home --shell /usr/sbin/nologin opspilot
# The same paths as in stage 1: the environment's python is a link to /opt/python/...
COPY --from=python /opt/python /opt/python
COPY --from=python /opt/venv /opt/venv
COPY --from=model /models /models
WORKDIR /app
COPY opspilot_detector/ ./opspilot_detector/
COPY serve.py ./
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MODEL_DIR=/models/model-v2
# PYTHONUNBUFFERED: each log line out at once, not when a buffer fills. PYTHONDONTWRITEBYTECODE: our two modules
# aren't cached as .pyc (they can't be: read-only filesystem).
# A number, not a name: Kubernetes (runAsNonRoot) can only check that a numeric user isn't root (0)
USER 10001:10001
EXPOSE 8090
ENTRYPOINT ["python", "serve.py"]
