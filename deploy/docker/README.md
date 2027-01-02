# deploy/docker

Local development stack (Docker Compose): **PostgreSQL**, **Kafka** and **Redis**, and, with the profile `apps`,
**the whole shop**: the four Java services as containers (step 3.2). No JDK needed for that.

## First-time setup
```bash
cd deploy/docker
cp .env.example .env          # then replace every change-me, e.g. with: openssl rand -hex 16
```
`.env` holds real passwords and is gitignored — never commit it. If you made your `.env` before a new variable was
added to `.env.example` (e.g. `REDIS_PASSWORD`), add it by hand: `docker compose up` names any that are missing.

## The short way: `make`
In the repo root, `make` lists these commands. Each only runs what this page describes, and prints it:

| Command | What it does |
|---|---|
| `make up` | builds and starts the shop and waits until it is healthy; makes a missing `.env` with random passwords first |
| `make web` | the shop's website, for <http://localhost:8080/>: builds it into [`web/site/`](web/README.md). Before or after `make up`, and again after a change (needs Node.js 22.18 or newer) |
| `make down` | stops it; the orders and the stock are kept |
| `make reset` | starts over: **deletes every order, payment and event**; the stock is back to the first day's |
| `make bad-release` | order-service as [the release `v2-bad`](../../services/order-service/README.md#the-bad-release): 3 in 10 order requests fail |
| `make rollback` | back to the good release, `v1` |
| `make fault-status` | which of the two runs, and how many order requests have failed since it was started |
| `make seed` | the tables and the ten products; each service does it by itself when it starts |
| `make test` | every test of the shop (needs Java 21, uv and Docker; the shop must be down) |

`make up` also ends a bad release: the release is a setting of one start, and nothing remembers it.

## Start / stop (from the repo root)
Two ways to use it:
- **Infrastructure only** (no profile): Postgres, Kafka, Redis. You run the services yourself (`java -jar …`, your IDE,
  or the [end-to-end tests](../../e2e/README.md)).
- **The whole shop** (`--profile apps`): the same plus the four services in containers, gateway on `localhost:8080`.

Use one or the other. If a service runs both on your machine and in Docker, the two copies join the same Kafka
consumer group and split the messages between them.

```bash
# Infrastructure only
docker compose -f deploy/docker/docker-compose.yml up -d      # start
docker compose -f deploy/docker/docker-compose.yml ps -a      # status: wait for "healthy"; kafka-init ends as "Exited (0)" = done
docker compose -f deploy/docker/docker-compose.yml down       # stop, keep data
docker compose -f deploy/docker/docker-compose.yml down -v    # stop AND delete all data

# The whole shop: builds the four images (from services/Dockerfile) and waits until everything is healthy
docker compose -f deploy/docker/docker-compose.yml --profile apps up -d --build --wait
docker compose -f deploy/docker/docker-compose.yml --profile apps ps -a
docker compose -f deploy/docker/docker-compose.yml --profile apps down   # stop everything, keep data
```
**Stop the shop with `--profile apps` too.** A plain `down` only knows the services without a profile: it removes
Postgres, Kafka and Redis and leaves the four services running without them.

## The shop (profile `apps`)
The four services run from images built by [`services/Dockerfile`](../../services/Dockerfile) (step 3.1,
[ADR 0008](../../docs/adr/0008-phase3-foundations.md)), tagged `opspilot/<service>:dev`. Compose **always builds them
and never downloads** (`pull_policy: build`): otherwise it first tries to pull `opspilot/<service>` from Docker Hub,
where anyone could publish an image under that name. When nothing changed, the build takes about 2 s.

| Service | On your machine | Inside the network | Memory limit |
|---|---|---|---|
| api-gateway | `localhost:8080` (the front door, and the website after `make web`) | `api-gateway:8080` | 384 MB |
| order-service | `localhost:18081` (8081 is often taken by other dev tools) | `order-service:8081` | 512 MB |
| payment-service | `localhost:8082` | `payment-service:8082` | 512 MB |
| inventory-service | `localhost:8083` | `inventory-service:8083` | 512 MB |

All ports are published on `127.0.0.1` only. Inside the network the services reach the rest by name: `postgres:5432`,
`kafka:19092`, `redis:6379`. Passwords come from `.env`, as for the infrastructure; the gateway has the demo logins
(viewer / engineer / admin) on and makes a temporary JWT key at every start.

**Start order and health.** Each service is *healthy* once its `/actuator/health/readiness` answers UP (checked with
`curl` inside the container). The three services wait until Postgres (and Redis, for inventory) is healthy and
`kafka-init` has created the topics; the gateway waits until the three services are healthy. Healthy means *ready for
HTTP*, not that the Kafka listeners already have their partitions; normally that follows within a second.

**Locked down like in Kubernetes later:** read-only file system (only `/tmp` writable, in memory), no Linux
capabilities, no privilege escalation, user 10001. Docker restarts a service that stops on its own
(`restart: unless-stopped`), but not one that is only unhealthy; Kubernetes does that (Phase 4).

**Change a setting for one start** (values from your shell win over the file's defaults):
```bash
PAYMENT_FAILURE_RATE=1.0 docker compose -f deploy/docker/docker-compose.yml --profile apps up -d payment-service   # a provider that refuses everything
docker compose -f deploy/docker/docker-compose.yml --profile apps up -d payment-service                           # back to normal
```
Can be set this way: `PAYMENT_FAILURE_RATE` (0.0), `PAYMENT_LATENCY_MS` (100), `GATEWAY_CIRCUIT_OPEN_FOR` (30s),
`RELEASE` (v1), `FAULT_FAIL_RATE` (0.3), and the two below.

**An order takes about 3 s here, on purpose.** `RESERVE_DELAY_MS` (1000) and `PAYMENT_DELAY_MS` (1500) give each step its
time, so that a customer can watch the order go from step to step. Only this file sets them: on Kubernetes an order is
through in 1–2 s, as before. Both 0 gives the same speed here.

**Without Postgres** the services answer 503 with `Retry-After: 2` after 1.5 s, and work again by themselves once it is back.

**Good to know**
- `up` / `start` for one service also runs `kafka-init` again (about 10 s), because the service depends on it. To
  restart a single service quickly: `docker compose … --profile apps up -d --no-deps <service>`.
- `docker compose stop` ends Java with SIGTERM: it takes no new requests, finishes the running ones (at most 8 s; Docker
  kills after 10) and ends with exit code 143. Without any it takes under a second. The Kafka consumers leave their
  group, so a restart gets its partitions at once.
- If your Mac sleeps in the middle of `up --wait`, it can report "unhealthy" and give up: the health checks' grace
  period runs out while everything is paused. Run it again. If everything feels slow after a long sleep, restart
  Docker Desktop.

**Measured** (2026-11-05, MacBook Air M2, Docker with 3.8 GB): from nothing (images deleted) to everything healthy
in 47 s, 29 s when the images exist; the first order through `:8080` `CONFIRMED` 3.2 s after the `POST`
(before the steps got their own time, see above); about 1.6 GB
of memory for the whole shop (services 235–330 MB each); a service whose Java process ended on its own was started
again by Docker and healthy again within seconds.

## Observability (profile `obs`, step 6.6)
The cluster's observability stack (Phase 6) for the shop on your machine, so you can actually open the dashboards
and traces ([ADR 0015](../../docs/adr/0015-observability-before-go-live.md)). It lives in a second file,
[`docker-compose.obs.yml`](docker-compose.obs.yml), added on top of the first one:
```bash
docker compose -f deploy/docker/docker-compose.yml -f deploy/docker/docker-compose.obs.yml \
  --profile apps --profile obs up -d --build --wait
deploy/docker/obs-check.sh       # an order followed through metrics, its trace and its logs; Grafana's dashboards have data
docker compose -f deploy/docker/docker-compose.yml -f deploy/docker/docker-compose.obs.yml \
  --profile apps --profile obs down       # stop (add -v to also drop the stored metrics and logs)
```

| Tool | Open | What it holds |
|---|---|---|
| Grafana 13.3.0 | http://localhost:3000 (user `admin`, password `GRAFANA_ADMIN_PASSWORD` from `.env`) | the six OpsPilot dashboards (*Dashboards*, tag `opspilot`) |
| Prometheus v3.15.1 | http://localhost:9090 | metrics, scraped every 15 s from `/actuator/prometheus`; the SLO alert rules (*Alerts* tab) |
| Jaeger 2.23.0 | http://localhost:16686 | traces: one order = one trace through gateway → order → inventory → payment |
| Loki 3.7.10 | (through Grafana → *Explore* → Loki) | the services' JSON log lines, searchable by `trace_id` |
| OpenTelemetry Collector 0.165.0 | (no UI) | receives the agent's traces and logs, sends them on to Jaeger and Loki |
| Kafka Exporter v1.11.0 | (no UI) | asks Kafka for consumer lag and messages per topic, for Prometheus (the Kafka dashboard) |

What the second file changes in the shop: the **OpenTelemetry agent is switched on** in the four services (it is in
every image, off by default — step 6.2b), logs are **JSON** (ECS), and the latency histograms are on: the same settings
the Helm chart uses on the cluster. The **dashboards and SLO rules are not copied**: Grafana and Prometheus read them
straight from [`deploy/helm/monitoring`](../helm/monitoring), so the laptop and the cluster can never drift apart.
Every port is on `127.0.0.1` only.

**Empty here, by design:** the panels that need Kubernetes (CPU / memory per container, pods, restarts). Everything
else fills within a minute of traffic. The Kafka panels come from the Kafka Exporter: the same exporter Strimzi runs in
the cluster (step 6.1c), here as its own container, pinned by digest because it is a one-person project.

**Memory:** about 1 GB more than the shop alone (each service may use 128 MB more, for the agent, plus the six
tools). With the 8 GB Mac, close other apps first. Proven in CI's e2e workflow on every pull request that
touches the services or `deploy/docker`.

## PostgreSQL
One container, **one database + one login per service** (database-per-service):

| Database | User | Password env var | Used by |
|---|---|---|---|
| `orders` | `orders_user` | `ORDERS_DB_PASSWORD` | order-service |
| `inventory` | `inventory_user` | `INVENTORY_DB_PASSWORD` | inventory-service |
| `payments` | `payments_user` | `PAYMENTS_DB_PASSWORD` | payment-service |

Each user can connect **only** to its own database. The databases are created by
`postgres/init/01-create-service-databases.sh`, which Postgres runs **only on first start** (empty volume).
If you change passwords in `.env` later, run `down -v` and `up -d` again to re-create them.

Open a SQL shell: `docker exec -it opspilot-postgres psql -U postgres`

## Kafka
One Kafka node in **KRaft** mode (broker and controller in one container, no ZooKeeper), image `apache/kafka:4.2.2`,
Java heap capped at 512 MB (about 320 MB in use when idle).

| Client | Connects to |
|---|---|
| The services on your machine (`java -jar …`) | `localhost:9092` |
| Other containers in this compose file | `kafka:19092` |

There is no password or TLS locally, so the port is published on `127.0.0.1` only (not reachable from your network).

**Topics** are listed in [`kafka/topics.txt`](kafka/topics.txt), 3 partitions each. The one-shot `kafka-init` container
creates them once Kafka is healthy, on every `up`, and skips topics that already exist. Kafka's automatic topic
creation is **off**, so a misspelled topic name fails instead of quietly creating a new topic. To add a topic, add a
line to `topics.txt` and run `up -d` again. (`kafka-init` warns about `.` in topic names; that is harmless here,
because no topic name uses `_`.)

**Check it:** `deploy/docker/kafka/smoke-test.sh` verifies that every topic exists with 3 partitions, that messages
with the same key stay in one partition and in order, and that a misspelled topic is refused. It writes only to a
throwaway topic, never to the real ones.

Kafka's command-line tools live inside the container:
```bash
# Describe a topic (partitions, leader)
docker exec opspilot-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --describe --topic orders.events
# Read every message in a topic, with its key (Ctrl+C to stop)
docker exec -it opspilot-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic orders.events --from-beginning --formatter-property print.key=true
```

## Redis
One Redis 7 (`redis:7.4.12-alpine`) for the API gateway's **rate-limit counters** (`ratelimit:*`, step 2.9) and
inventory's **product cache** (`inventory:product:v1:*`, step 2.10). All of it is short-lived, so Redis keeps it **in memory only** (no snapshots, no
append-only file): a restart starts empty, and that is fine. Capped at 64 MB; when full, it drops the least recently
used keys (`allkeys-lru`). About 10 MB in use.

| Client | Connects to | Password |
|---|---|---|
| The gateway and inventory-service on your machine | `localhost:6379` | `REDIS_PASSWORD` from `.env` |
| Other containers in this compose file | `redis:6379` | the same |

The port is published on `127.0.0.1` only, and a password is required anyway (`NOAUTH Authentication required`
without it). Inside the container, `redis-cli` logs in by itself (`REDISCLI_AUTH`):
```bash
docker exec opspilot-redis redis-cli ping                                   # PONG
docker exec opspilot-redis redis-cli --scan --pattern 'ratelimit:*'         # the gateway's counters (SCAN never blocks Redis)
docker exec opspilot-redis redis-cli zcard 'ratelimit:orders:user:demo:admin'   # requests counted in the current window
docker exec opspilot-redis redis-cli --scan --pattern 'inventory:product:*'  # inventory's cached products
docker exec opspilot-redis redis-cli ttl 'inventory:product:v1:SKU-1'        # seconds until that copy expires
```
