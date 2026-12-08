# One recipe for all four Java services. Build from services/ and pick the service:
#   docker build --build-arg SERVICE=order-service -t opspilot/order-service:dev .
# Three stages, each with one job: build the jar → split it into layers → a small run image (JRE + layers only).
# Only the last stage becomes the image; the JDK, Maven and the sources stay behind. Why these choices: ADR 0008.

# ── 1. build: Maven builds the jar ──────────────────────────────────────────────────────────────────────────────────
# --platform=$BUILDPLATFORM: run on the build machine's own chip. A jar is the same on every chip, so an
# amd64 + arm64 build compiles once and never runs Maven under (slow) emulation.
FROM --platform=$BUILDPLATFORM eclipse-temurin:21.0.13_9-jdk-noble AS build
ARG SERVICE
WORKDIR /src
# Every pom first: Maven reads all modules the parent lists, even when it builds only one
COPY mvnw pom.xml ./
COPY .mvn .mvn
COPY common-events/pom.xml common-events/
COPY common-messaging/pom.xml common-messaging/
COPY order-service/pom.xml order-service/
COPY inventory-service/pom.xml inventory-service/
COPY payment-service/pom.xml payment-service/
COPY api-gateway/pom.xml api-gateway/
# Then only the code this image is made of: a change in another service leaves this build's cache valid
COPY common-events/src common-events/src
COPY common-messaging/src common-messaging/src
# ${SERVICE:?…}: stop with this message if no SERVICE was given (BuildKit checks COPY sources before any RUN)
COPY ["${SERVICE:?is required, e.g. --build-arg SERVICE=order-service}/src", "${SERVICE}/src"]
# -pl: this service, -am: plus the modules it uses. Tests already ran (./mvnw verify, CI); not again here.
# The cache mount keeps Maven's downloads (~/.m2) between builds on this machine; it is not part of any image.
# sharing=locked: Compose builds the four images at once, and two Maven processes must not write the same folder.
RUN --mount=type=cache,target=/root/.m2,sharing=locked \
    ./mvnw --batch-mode --no-transfer-progress -pl "$SERVICE" -am -DskipTests package \
 && cp "$SERVICE"/target/"$SERVICE"-*.jar /app.jar

# ── 2. layers: split the jar (still on the build chip) ────────────────────────────────────────────────────────────
# The jar's BOOT-INF/layers.idx says which file goes into which layer. Result: app.jar (only our classes) + lib/
FROM build AS layers
RUN java -Djarmode=tools -jar /app.jar extract --layers --destination /layers

# ── 3. run: what actually ships ─────────────────────────────────────────────────────────────────────────────────────
FROM eclipse-temurin:21.0.13_9-jre-noble
ARG SERVICE
# Links the image to the repo (GHCR shows it on the repo page) and says what is inside
LABEL org.opencontainers.image.source="https://github.com/HARITH935/OpsPilot" \
      org.opencontainers.image.title="opspilot-${SERVICE}" \
      org.opencontainers.image.description="OpsPilot ${SERVICE} (Spring Boot)"
# Ubuntu's security fixes published since the base image was made (Trivy fails CI on known HIGH / CRITICAL holes,
# step 3.5a); the package lists are deleted again so they don't stay in the image.
# Then the user the service runs as: no password, no login shell, no home directory.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 opspilot \
 && useradd --system --uid 10001 --gid opspilot --no-create-home --shell /usr/sbin/nologin opspilot
WORKDIR /app
# The OpenTelemetry Java agent (step 6.2b): with it, the service sends a trace of every request (HTTP in and out,
# database, Kafka, Redis) and its log lines to the OpenTelemetry Collector, without a line of our code changing. It is
# only a file here, switched OFF: it runs only when JAVA_TOOL_OPTIONS=-javaagent:/otel/opentelemetry-javaagent.jar is
# set, which the Helm chart does (Compose doesn't: it has no Collector). Version 2.34.0 (released 2026-11-18), from
# Maven Central; --checksum makes the build fail if the download is not exactly that file (the SHA-1 Maven Central
# publishes for it matched the file this SHA-256 was taken from). Owned by root; --chmod=644 because a downloaded file
# is otherwise 600 (root only), and the service (user 10001) must be able to read it.
ADD --chmod=644 --checksum=sha256:da44154cea128257779c8a782b9651fd7c0c6aa177cd3810f9a867ac8509555d \
    https://repo1.maven.org/maven2/io/opentelemetry/javaagent/opentelemetry-javaagent/2.34.0/opentelemetry-javaagent-2.34.0.jar \
    /otel/opentelemetry-javaagent.jar
# Least often changed first: a new build of our code only replaces the last, small layer.
# The files stay owned by root, so the service can read its code but never change it.
COPY --from=layers /layers/dependencies/ ./
COPY --from=layers /layers/spring-boot-loader/ ./
COPY --from=layers /layers/snapshot-dependencies/ ./
COPY --from=layers /layers/application/ ./
# A number, not a name: Kubernetes (runAsNonRoot) can only check that a numeric user isn't root (0)
USER 10001:10001
# Heap up to 50% of the container's memory limit (the JVM's default is 25%); the rest is for Java's own memory
# outside the heap (classes, threads, buffers). More JVM options: env JAVA_TOOL_OPTIONS.
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=50", "-jar", "app.jar"]
