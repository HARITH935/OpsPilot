# Running OpsPilot

The short version is in the [README](../README.md#run-locally). This page has every way to run it: in Docker,
service by service, on a local Kubernetes cluster, and with the observability stack.

The shop is three services and an API gateway, with PostgreSQL, Kafka and
Redis, in Docker Compose or on Kubernetes. The services talk through Kafka (the order saga): an order is reserved and priced by inventory, charged by
payment, then confirmed (stock committed), or cancelled (out of stock, or payment failed and the stock released).

## The quick way: everything in Docker
**You need:** Docker Desktop (running). No JDK.
```bash
make up                                     # makes deploy/docker/.env with random passwords, builds, starts, waits
curl 'localhost:8080/api/products?size=3'   # the shop's front door
make web                                    # its website: http://localhost:8080/ (needs Node.js 22.18 or newer)
make down                                   # stop (keeps the data)
```
This builds the four service images and starts them with Postgres, Kafka and Redis, each one only after what it
needs is healthy (about 1.6 GB of memory). Details, ports and settings: [deploy/docker](../deploy/docker/README.md#the-shop-profile-apps);
the other commands, among them one that puts a bad release in place: [`make`](../deploy/docker/README.md#the-short-way-make).

## The developer way: services on your machine
**You need:** JDK 21 and Docker Desktop (running). Docker runs only Postgres, Kafka and Redis (no profile); stop the
shop above first, or each service runs twice.

```bash
# 1. Postgres, Kafka and Redis: copy the template, fill in your own passwords, start them (Kafka's topics are created for you)
cp -n deploy/docker/.env.example deploy/docker/.env   # -n: never overwrites a .env you already have
docker compose -f deploy/docker/docker-compose.yml up -d
deploy/docker/kafka/smoke-test.sh                     # optional: checks Kafka and its topics

# 2. Build and test everything (the tests start throwaway Postgres containers, so Docker must be running)
cd services && ./mvnw verify && cd ..

# 3. Start each service in its own terminal (run from the repo root)
DB_PASSWORD=$(grep '^ORDERS_DB_PASSWORD=' deploy/docker/.env | cut -d= -f2) \
  java -Xmx256m -jar services/order-service/target/order-service-0.0.1-SNAPSHOT.jar
DB_PASSWORD=$(grep '^INVENTORY_DB_PASSWORD=' deploy/docker/.env | cut -d= -f2) \
  REDIS_PASSWORD=$(grep '^REDIS_PASSWORD=' deploy/docker/.env | cut -d= -f2-) \
  java -Xmx256m -jar services/inventory-service/target/inventory-service-0.0.1-SNAPSHOT.jar   # Redis: its product cache
DB_PASSWORD=$(grep '^PAYMENTS_DB_PASSWORD=' deploy/docker/.env | cut -d= -f2) \
  java -Xmx256m -jar services/payment-service/target/payment-service-0.0.1-SNAPSHOT.jar

# 4. The front door on :8080 (tell it where order-service is if you moved it, e.g. ORDER_SERVICE_URL=http://localhost:18081),
#    with the demo logins viewer / engineer / admin (their password is DEMO_USERS_PASSWORD in deploy/docker/.env)
#    and the rate limiter's Redis (REDIS_PASSWORD)
DEMO_USERS_ENABLED=true DEMO_USERS_PASSWORD=$(grep '^DEMO_USERS_PASSWORD=' deploy/docker/.env | cut -d= -f2-) \
  REDIS_PASSWORD=$(grep '^REDIS_PASSWORD=' deploy/docker/.env | cut -d= -f2-) \
  java -Xmx128m -jar services/api-gateway/target/api-gateway-0.0.1-SNAPSHOT.jar
```
`-Xmx256m` keeps each service small (about 700 MB for all three, plus about 150 MB for the gateway). If a port is
taken, add `SERVER_PORT=<free port>` in front, e.g. `SERVER_PORT=18081` for order-service.

**Use port 8080 for everything:** the [API gateway](../services/api-gateway/README.md) sends `/api/orders/**`,
`/api/products/**` and `/api/payments/**` to the right service. A stopped service answers 503 there, a too slow one 504.
Reading and ordering are open to everyone. Adding a product needs an ADMIN token: log in with `POST /auth/token`,
then send `Authorization: Bearer <token>` ([how](../services/api-gateway/README.md#login-and-roles-jwt)).
Too many requests in a short time get **429** with `Retry-After`: 10 per second per address without a token, 20 with
one ([rate limiting](../services/api-gateway/README.md#rate-limiting)). To see it under load, run the Locust test in
[`loadgen/`](../loadgen/README.md) (needs [uv](https://docs.astral.sh/uv/)). A product read (`GET /api/products/{sku}`) is
answered from a Redis copy for up to 60 s, deleted as soon as its stock changes ([product cache](../services/inventory-service/README.md#product-cache)).
Each route has its own timeout (2 s → 504), a circuit breaker (503 at once for 30 s after half of the last 20 calls
failed) and, for GET, up to 3 retries with random waits ([resilience](../services/api-gateway/README.md#resilience-timeout-circuit-breaker-retries-per-route)).
payment-service protects its calls to the payment provider the same way, plus a bulkhead: a failed payment says why
(`PROVIDER_ERROR`, `PROVIDER_TIMEOUT` or `PROVIDER_UNAVAILABLE`, [details](../services/payment-service/README.md#protection-around-the-provider)).

| Service | Port | Try it | Full API |
|---|---|---|---|
| **api-gateway** | **8080** | `curl 'localhost:8080/api/products?size=3'` (any path below works here) | [README](../services/api-gateway/README.md) |
| order-service | 8081 | `curl -i -X POST localhost:8081/api/orders -H 'Content-Type: application/json' -d '{"customerId":"c-1","items":[{"sku":"SKU-1","qty":2}]}'` | [README](../services/order-service/README.md) |
| inventory-service | 8083 | `curl 'localhost:8083/api/products?size=3'` | [README](../services/inventory-service/README.md) |
| payment-service | 8082 | `curl localhost:8082/api/payments` | [README](../services/payment-service/README.md) |

Every service also has `/actuator/health` (plus `/liveness` and `/readiness`) and `/actuator/prometheus`.
With all three running, a new order is `CONFIRMED` about 1–2 s after the `POST` (check `GET /api/orders/{id}`); in Docker
Compose it takes about 3 s, so that one can watch its steps.
Start payment-service with `PAYMENT_FAILURE_RATE=1.0` in front to see the other ending: `CANCELLED` with reason
`PAYMENT_FAILED`, and the stock back on sale. Leave payment-service off and the order is `CANCELLED` with reason
`TIMEOUT` about 30 s later (the saga timeout), its stock released too. Start payment-service after that: it charges
the order late, and the money is refunded within about a second (`GET /api/payments?status=REFUNDED`).

**Check it all at once:** the [end-to-end tests](../e2e/README.md) start the shop in Docker (the same images as the quick
way, built from the current code) and play through what can happen to an order: confirmed, out of stock, payment failed, a
bad release, a service that is killed, a shop without its database. About 6 minutes on GitHub's machine. Needs only Docker and
[uv](https://docs.astral.sh/uv/); stop your own running services or the shop first:
```bash
cd e2e && uv sync && uv run pytest
```

**Images (Phase 3):** one [Dockerfile](../services/Dockerfile) builds an image of any of the four services, with no
JDK or Maven on your machine: `cd services && docker build --build-arg SERVICE=order-service -t opspilot/order-service:dev .`
Non-root, layered (a code change replaces ~100 kB), for amd64 and arm64. Details: [services/README.md](../services/README.md#container-images).

**Kubernetes (Phase 4):**
- `deploy/k3s/kind-up.sh` creates a local one-node kind cluster in about 3.5 minutes. It comes with OpsPilot's
  namespaces (strict Pod Security), metrics-server and the operators for PostgreSQL (CloudNativePG) and Kafka (Strimzi).
- `deploy/k3s/secrets-from-env.sh` and two Helm charts add the data layer, each checked by `helm test`:
  - [`postgres`](../deploy/helm/README.md#postgres): PostgreSQL 16, one database and login per service
  - [`redis`](../deploy/helm/README.md#redis): our own Redis chart (a StatefulSet)
  - [`kafka`](../deploy/helm/README.md#kafka): Kafka 4.2.2 and its 8 topics, run by the Strimzi operator
- `deploy/k3s/shop-up.sh` brings up the whole shop: Secrets, the data layer, then the four services from one
  [generic chart](../deploy/helm/README.md#opspilot-the-four-services). `helm test opspilot -n opspilot-apps` places an
  order through the gateway and waits until it is CONFIRMED.
- The front door is **Traefik with the Gateway API** ([ADR 0013](adr/0013-traefik-and-gateway-api.md); Ingress-NGINX
  was retired in March 2026): `curl http://localhost/api/products` reaches the shop; only `/api`, `/auth` and
  `/.well-known` are routed.
- **Closed by default** ([ADR 0014](adr/0014-network-policies.md)): NetworkPolicies let each pod reach only
  what it needs (e.g. payment-service reaches Kafka and its database, not Redis or the other services).
- **Scales and heals itself:** order, inventory and payment each scale between 1 and 3 pods on CPU (an HPA; 3
  because each Kafka topic has 3 partitions), and killed pods, services or the data layer, are replaced on their own.
- Needs Docker Desktop with 5 GB; stop the Compose stack first. The laptop runs a one-node cluster; the full
  three-node cluster, with the load test and the kill test, runs in CI (`k8s`).
- Details: [deploy/k3s](../deploy/k3s/README.md), [ADR 0009](adr/0009-lean-local-kubernetes.md),
  [ADR 0010](adr/0010-postgres-on-kubernetes.md), [ADR 0011](adr/0011-kafka-on-kubernetes.md),
  [ADR 0012](adr/0012-one-generic-service-chart.md), [ADR 0013](adr/0013-traefik-and-gateway-api.md),
  [ADR 0014](adr/0014-network-policies.md).

**Observability (Phase 6):** the shop with Prometheus, Grafana, Loki, Jaeger and the OpenTelemetry Collector, on
your machine (about 1 GB more than the shop alone):
```bash
docker compose -f deploy/docker/docker-compose.yml -f deploy/docker/docker-compose.obs.yml \
  --profile apps --profile obs up -d --build --wait
deploy/docker/obs-check.sh     # then Grafana http://localhost:3000 (admin + GRAFANA_ADMIN_PASSWORD) · Jaeger http://localhost:16686
```
The same dashboards and SLO alert rules as on the cluster ([deploy/helm/monitoring](../deploy/helm/README.md)), read from
the same files. Details: [deploy/docker](../deploy/docker/README.md#observability-profile-obs-step-66),
[ADR 0015](adr/0015-observability-before-go-live.md).
