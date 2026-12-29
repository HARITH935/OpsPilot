# The Codespace's Linux (ADR 0046): what the lab's scripts need, in the versions CI uses. Docker itself is a building
# block of its own, in devcontainer.json.
FROM mcr.microsoft.com/devcontainers/base:3.0.14-ubuntu24.04
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
# kind, kubectl and Helm: the script the workflows use (fixed versions, checked by SHA-256)
COPY .github/scripts/install-k8s-tools.sh /tmp/
RUN bash /tmp/install-k8s-tools.sh /usr/local/bin && rm /tmp/install-k8s-tools.sh
# Images of Docker Hub from Google's public copy first (docker-hub.toml says why): this one is for the images built here
RUN mkdir -p /etc/docker && echo '{"registry-mirrors": ["https://mirror.gcr.io"]}' > /etc/docker/daemon.json
