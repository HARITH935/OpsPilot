# The sandbox (step 10.4, ADR 0033): where a fix the agent wrote is built and tested before any pull request.
# This commit's Java sources, the JDK, and every library and plugin Maven needs, so a build needs no network: the Job
# runs with every connection blocked (deploy/k8s/network-policies.yaml). Never published: CI builds it and loads it
# into the kind nodes (deploy/k3s/sandbox-up.sh). Built from services/, with this folder as a second context:
#   docker build -f deploy/sandbox/Dockerfile --build-context sandbox=deploy/sandbox -t opspilot-sandbox:dev services
FROM eclipse-temurin:21.0.13_9-jdk-noble

LABEL org.opencontainers.image.source="https://github.com/HARITH935/OpsPilot" \
      org.opencontainers.image.title="opspilot-sandbox" \
      org.opencontainers.image.description="OpsPilot's sandbox: builds and tests a proposed fix offline"

# The user the build runs as (the Pod Security level "restricted" wants a non-root user); its home holds ~/.m2
RUN groupadd --system --gid 10001 sandbox \
 && useradd --system --uid 10001 --gid sandbox --home-dir /home/sandbox --create-home --shell /usr/sbin/nologin sandbox

USER 10001:10001
WORKDIR /src
# services/ as .dockerignore leaves it: sources and poms, no target/ folders, no .env or key files
COPY --chown=10001:10001 . .
COPY --from=sandbox --chmod=755 run.sh /usr/local/bin/sandbox-run

# Online, once: every library and plugin a build of any service needs (and the Maven wrapper's Maven) into ~/.m2, so
# the sandbox's runs need no network (run.sh --warm)
RUN sandbox-run --warm

ENTRYPOINT ["sandbox-run"]
