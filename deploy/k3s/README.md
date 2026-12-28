# deploy/k3s

Kubernetes clusters for OpsPilot (Phase 4, [ADR 0009](../../docs/adr/0009-lean-local-kubernetes.md)):
- the **local kind cluster**, one node, for looking around
- the **full cluster in CI**, three nodes, where every change to the charts is proven (see below)

There is no cloud VM: no credit card, so Phase 5 publishes from CI and GitHub Pages instead
([ADR 0016](../../docs/adr/0016-publish-without-a-cloud-vm.md)). The CI cluster is the real one.

## The local cluster (kind, one node)
**kind** ("Kubernetes in Docker") runs each Kubernetes node as a Docker container. Ours has **one node**, which is the
control plane and the worker at the same time: three don't fit on an 8 GB Mac. The full three-node version runs in CI
(step 4.5, below).

**You need:** Docker Desktop with **5 GB** of memory (Settings → Resources → Advanced → Memory limit), `kind`,
`kubectl` (1.35–1.37, e.g. `brew install kubernetes-cli`), `helm` and `deploy/docker/.env` (copied from
`.env.example`, with real passwords). Stop the Compose stack first
(`docker compose -f deploy/docker/docker-compose.yml --profile apps down`): both together don't fit.

```bash
deploy/k3s/kind-up.sh                          # create: ~3.5 min (two operators), ends with the node "Ready"
deploy/k3s/shop-up.sh                          # the whole shop: Secrets, postgres, kafka, redis, the 4 services
helm test opspilot -n opspilot-apps            # an order through the gateway → CONFIRMED (7 checks)
curl http://localhost/api/products             # the shop through the front door (Traefik + Gateway API, step 4.6a)
deploy/k3s/front-door-check.sh                 # from outside: routed paths, 404s, an order to CONFIRMED, real client IP
deploy/k3s/pod-kill-check.sh                   # kill the services, then the data layer: back + orders again? (step 4.7b) ~6 min
deploy/k3s/hpa-check.sh                        # the HPAs under real Locust load (step 4.7a): ~4-6 min, needs loadgen's uv
kubectl get pods -A                            # everything that runs
kubectl top node                               # CPU + memory (metrics-server)
docker stop opspilot-control-plane             # pause: frees the memory, keeps the cluster and its downloaded images
docker start opspilot-control-plane            # ...and back (~3 min until everything is ready again)
kind delete cluster --name opspilot            # delete: 1 s, nothing is kept (the next start downloads ~1 GB again)
```

Each part on its own (what `shop-up.sh` does, in this order):

```bash
deploy/k3s/secrets-from-env.sh                 # the Secrets, from deploy/docker/.env (same passwords as Compose)
helm upgrade --install postgres deploy/helm/postgres -n opspilot-data
kubectl wait cluster/postgres -n opspilot-data --for=condition=Ready --timeout=10m
helm upgrade --install kafka deploy/helm/kafka -n opspilot-data
kubectl wait kafka/kafka -n opspilot-data --for=condition=Ready --timeout=12m
helm upgrade --install redis deploy/helm/redis -n opspilot-apps --wait
helm dependency build deploy/helm/opspilot && helm upgrade --install opspilot deploy/helm/opspilot -n opspilot-apps --wait --timeout 10m
helm test postgres -n opspilot-data            # 11 checks; also: helm test redis -n opspilot-apps (9), helm test kafka -n opspilot-data (13)
```

| File | What it is |
|---|---|
| [`kind-config.yaml`](kind-config.yaml) | the cluster: one node, Kubernetes 1.36.4 (pinned by digest), ports 80 / 443 on 127.0.0.1 for the Ingress (step 4.6) |
| [`kind-up.sh`](kind-up.sh) | creates the cluster, applies the namespaces, installs metrics-server, the operators (CloudNativePG for PostgreSQL, Strimzi for Kafka) and the front door (the Gateway API's object types, checked by SHA-256, and Traefik) |
| [`metrics-server-values.yaml`](metrics-server-values.yaml) | metrics-server's settings (chart 3.14.0): small resources, `--kubelet-insecure-tls` (local only) |
| [`cnpg-values.yaml`](cnpg-values.yaml) | the CloudNativePG operator's settings (chart 0.29.1 = operator 1.30.1): image pinned by digest, watches only `opspilot-data` |
| [`strimzi-values.yaml`](strimzi-values.yaml) | the Strimzi operator's settings (chart 1.3.0): images pinned by digest, every Kafka pod set up for "restricted" |
| [`traefik-values.yaml`](traefik-values.yaml) | the front door's settings (Traefik chart 42.1.3 = v3.7.16, image pinned by digest): only the Gateway API, the node's port 80, in `kube-system` ([ADR 0013](../../docs/adr/0013-traefik-and-gateway-api.md)) |
| [`front-door-check.sh`](front-door-check.sh) | checks the shop from outside, through `http://localhost`: routed paths reach the gateway, everything else is 404, an order ends CONFIRMED, the gateway counts the client's real address |
| [`pod-kill-check.sh`](pod-kill-check.sh) | checks that killed pods come back (step 4.7b): every pod of the four services at once, then PostgreSQL + Kafka + Redis at once; each time how long until every part has a new Ready pod and until an order is CONFIRMED again, then `helm test opspilot`. Needs bash 4+ |
| [`hpa-check.sh`](hpa-check.sh) | checks the HPAs under real load (step 4.7a): runs Locust through the front door while watching every HPA, then checks at least one scaled past 1 replica, Locust itself PASSED (only correct 429s), every Deployment settled back to all pods Ready, and the saga still finished every order |
| [`secrets-from-env.sh`](secrets-from-env.sh) | creates the Secrets from `deploy/docker/.env`: the three database logins (in `opspilot-data` and `opspilot-apps`), `redis`, `redis-control` (the agent's own Redis, in `opspilot-agent`, 12.3), `gateway-demo-users`; and the gateway's key pair `gateway-jwt` (made once with `openssl`, then kept); refuses missing or `change-me` values; safe to run again |
| [`shop-up.sh`](shop-up.sh) | the whole shop in order: Secrets, postgres, kafka, redis, then the four services (umbrella chart), waiting for each; always the charts' values (`--reset-values`), plus one more values file if `SHOP_VALUES` names it (the chaos lab: `deploy/helm/opspilot/values-chaos.yaml`); safe to run again (8 s when all runs) |
| [`../k8s/namespaces.yaml`](../k8s/namespaces.yaml) | `opspilot-apps` and `opspilot-data`, with Pod Security rules |
| [`../helm/postgres`](../helm/README.md#postgres) | the PostgreSQL chart (step 4.2a) |
| [`../helm/redis`](../helm/README.md#redis) | the Redis chart (step 4.2b) |
| [`../helm/kafka`](../helm/README.md#kafka) | the Kafka chart (step 4.3) |
| [`../helm/opspilot`](../helm/README.md#opspilot-the-four-services) | the four services: the umbrella chart over the generic chart `service` (step 4.4) |

**Pod Security.** Kubernetes checks every new pod against its namespace's level. Both namespaces enforce
**restricted**: no root, no privilege escalation, all Linux capabilities dropped, seccomp on.
- `opspilot-apps`: our images were built for this (step 3.1); Redis runs as its user 999 (step 4.2b).
- `opspilot-data`: the CloudNativePG operator and PostgreSQL pass it too (step 4.2a; baseline before), and so do
  Strimzi and Kafka (step 4.3, with Strimzi's "restricted" setting).

**Secrets.** On this cluster they come from your `.env` file and are never in Git. The cloud cluster gets Sealed
Secrets (encrypted, safe in Git) in Phase 5: a sealed Secret only opens in the cluster that sealed it, and this one is
thrown away often ([ADR 0010](../../docs/adr/0010-postgres-on-kubernetes.md)).

Measured (2026-11-09, M2, Docker 4.8 GB):
- The empty cluster uses ~670 MB. A root pod is refused ("violates PodSecurity restricted:v1.36"), and our
  order-service image from GHCR runs in `opspilot-apps` as uid 10001.
- With PostgreSQL (step 4.2a) the node uses ~1.1 GiB: operator 19 MiB, PostgreSQL 45 MiB at rest.
- From nothing to a healthy database took 405 s, most of it downloading the 217 MB PostgreSQL image. A deleted
  PostgreSQL pod is back in ~13 s, with its data.
- With PostgreSQL and Redis (step 4.2b) the node uses ~1.23 GiB; Redis itself 5 MiB. A deleted Redis pod is back as
  `redis-0` in 4 s (empty: memory only). Scaled to 0 and back, it was ready in 3 s.
- With Kafka (step 4.3) the node uses ~2.06 GiB: broker 466 MiB, Strimzi 271 MiB, Topic Operator 156 MiB. Docker
  as a whole ~2.5 of 4.8 GB, under the 4.3 GB rule of ADR 0009. `kind-up.sh` 204 s; Kafka ready 264 s later. A
  deleted broker pod is back in 23 s, with its topics and messages.
- With the whole shop (step 4.4, 2026-11-11) the node uses ~3.7 GiB (each service 256-359 MiB), Docker ~3.6 of 4.8 GB.
  On a slow connection (~190 KB/s that day) the first `shop-up.sh` took over an hour of downloads; a re-run on a running
  shop 8 s. `docker stop` took 4 s; after `docker start` everything was ready again in 197 s.

**The laptop's limit (step 4.4).** The memory rule (Docker under 4.3 GB) held, but with the whole shop running:
- macOS swapped ~7-8 GB in and out per 30 idle seconds
- the gateway logged route and Redis timeouts
- both operators kept restarting with "leader election lost"
- **Docker's VM clock fell behind the Mac** (measured: 8.5 minutes) and was later corrected with a jump. After such
  a jump the saga's timeout job sees every open order as old and cancels it (`TIMEOUT`), and leases expire.

The fresh runs passed every check; after a stop / start on the stressed laptop, orders were cancelled by such clock
jumps. Restarting Docker Desktop resets the clock (it also stops every other container).

## The full cluster in CI (three nodes)
The laptop can't run the whole shop reliably (step 4.4: heavy swapping, timeouts, Docker's clock jumping), so the
real proof runs on GitHub's 16 GB runner: [`.github/workflows/k8s.yml`](../../.github/workflows/k8s.yml), required
check `k8s`, on every pull request that changes `deploy/helm/`, `deploy/k3s/` or `deploy/k8s/`.

1. kind 0.33.0, kubectl 1.36.6 and Helm 4.3.1, from [`install-k8s-tools.sh`](../../.github/scripts/install-k8s-tools.sh)
   (fixed versions, each checked by SHA-256)
2. a `.env` with random, masked passwords (exists only on that runner, for that run)
3. `KIND_CONFIG=deploy/k3s/kind-config-ci.yaml deploy/k3s/kind-up.sh`: [three nodes](kind-config-ci.yaml), one control
   plane + two workers
4. the observability stack (`obs-up.sh`, see below) before the shop, so Prometheus watches the shop from its start
   and runs during every test after it (step 6.1b)
5. `deploy/k3s/shop-up.sh`, then every chart's `helm test` (postgres, kafka, redis, opspilot), then
   `front-door-check.sh http://localhost` from the runner itself, the way a customer comes in, then the
   NetworkPolicy and killed-pod checks, `cold-start-check.sh` (a new inventory, order and payment pod's first 20 requests,
   each under 100 ms: the warm-up of step 4.8) and the autoscaling check; `obs-check.sh` last, when the shop has been busy
6. our pods must run on the workers only (the control plane keeps kind's "no ordinary pods" taint), and Pod Security
   "restricted" must be clean, in `opspilot-obs` too
7. on failure: every pod's description and log, the events, and what ran where, as the artifact `k8s-logs` (7 days)

The images are the ones named in `deploy/helm/opspilot/values.yaml`, exactly what would be deployed. A change to the
services' code is tested by `e2e` (Compose), and reaches Kubernetes once CI has published its images and the tag is
bumped.

## The observability stack (steps 6.1a–c, 6.2a, 6.5)
Prometheus, Alertmanager, Grafana, kube-state-metrics and the Prometheus Operator in `opspilot-obs`, from the upstream
chart kube-prometheus-stack 92.16.1 with [our values](kube-prometheus-stack-values.yaml)
([ADR 0015](../../docs/adr/0015-observability-before-go-live.md)).

```bash
deploy/k3s/obs-up.sh       # install / update (~2 min); creates the Secret grafana-admin from deploy/docker/.env
deploy/k3s/obs-check.sh    # proves it works: pods Ready, rules loaded, every target up, alerts reach
                           # Alertmanager, a test trace / log reach Jaeger / Loki, Grafana queries
                           # Prometheus + Loki and takes exactly the .env password; with the shop: one
                           # order = one trace, business metrics, 429s counted, every dashboard panel has data
```

**Run it in CI, not on the 8 GB laptop.** The stack itself is small (~850 Mi measured in CI), but it needs a cluster,
and the idle local cluster alone takes ~2.3 GB and two cores — enough to freeze the Mac. If you do run it locally,
`deploy/docker/.env` needs `GRAFANA_ADMIN_PASSWORD` (see `.env.example`), and a cluster made before step 6.1a needs
`kubectl apply -f deploy/k8s/namespaces.yaml` once for the new namespace.

Grafana has no route from outside on purpose. To open it: `kubectl port-forward -n opspilot-obs svc/obs-grafana
3000:80`, then <http://localhost:3000>, user `admin`, the password from `.env`.

**Traces and logs (6.2a).** Three more upstream charts, each at a fixed version: Jaeger 4.20.0 (one all-in-one pod,
traces in memory, at most 20 000), Loki 21.6.0 (one pod, logs on an emptyDir) and the OpenTelemetry Collector 0.183.2
in front of both — the one OTLP address (`otel-collector.opspilot-obs:4317` gRPC / `:4318` HTTP) that services send
to; it forwards traces to Jaeger and logs to Loki. Settings and reasons: [jaeger](jaeger-values.yaml),
[loki](loki-values.yaml), [collector](otel-collector-values.yaml). Grafana gets Loki as a data source; Jaeger not
yet, because Grafana's Jaeger plugin still calls the API that Jaeger 2.21+ removed (only `/api/v3` is left) — open
upstream as [grafana-jaeger-datasource#87](https://github.com/grafana/grafana-jaeger-datasource/issues/87). Traces are
seen in Jaeger's own UI: `kubectl port-forward -n opspilot-obs svc/jaeger 16686`, then <http://localhost:16686>.
`obs-check.sh` sends one made-up trace and one log line (random ids per run) and finds both, including the trace id
stored with the log line.

**Our services' traces and logs (6.2b, 6.2c).** Every image carries the OpenTelemetry Java agent (off by default); the
chart switches it on (`tracing.enabled`, the Collector's address in `tracing.collector`), so each request, query,
Kafka message and Redis call becomes a span, and log lines go to Loki with their trace id. On the console the services
log JSON (Elastic Common Schema, `trace_id` / `span_id` included). The NetworkPolicies let each service out to the
Collector on 4318 only. `obs-check.sh` takes a real order's log line from Loki and finds its trace in Jaeger, running
through all four services: the outbox saves the trace with each event and continues it when it sends (step 6.3), so
one order is one trace across HTTP and Kafka. The same trace id then finds that order's log lines in Loki from
order-, inventory- and payment-service.

**Dashboards and SLO alerts (6.4, 6.5).** The chart [`deploy/helm/monitoring`](../helm/README.md#monitoring-dashboards-and-slo-alerts)
adds six Grafana dashboards (folder "General", tag `opspilot`: Service Overview with the three SLOs on top, Saga
Health, Kafka, JVM, API Gateway, Cache) and the SLO alert rules (p95 < 300 ms, 5xx < 1%, orders decided within 30 s
> 99%). The services' business metrics feed them: `saga_orders_total`, `saga_duration_seconds` (order-service) and
`outbox_backlog_events`, `outbox_oldest_age_seconds` (order, inventory, payment). `obs-check.sh` sends 30 quick
anonymous requests so some are refused with 429, then runs **every panel's query through Grafana**: a query that
fails, or has no data, fails the check — a misspelt metric looks exactly like "no data". Only panels described as
"May be empty" (cache errors, cancellations) may have none. That each alert really fires is tested before the cluster
starts, by promtool against made-up numbers.

**Our services (6.1b).** The service chart ships a ServiceMonitor (only if the cluster knows that kind), so
Prometheus scrapes `/actuator/prometheus` of every pod of the four services; `MANAGEMENT_METRICS_DISTRIBUTION_
PERCENTILESHISTOGRAM_HTTP_SERVER_REQUESTS=true` in the chart's ConfigMap adds latency histograms (for p95 / p99)
without a new image. The NetworkPolicies let in exactly the Prometheus pods of `opspilot-obs` (namespace AND pod
label), on the app port — the same port as the API, so Prometheus could also call the API; a separate management
port would close that (a later hardening).

**PostgreSQL and Kafka (6.1c).** PodMonitors (these exporters have no Service): CloudNativePG's exporter in every
PostgreSQL instance (port 9187, opened for the Prometheus pods only) and Strimzi's Kafka Exporter (port 9404,
`kafka_consumergroup_lag` per consumer group). Strimzi opens 9404 to every pod with its own NetworkPolicy; accepted
as a known gap (read-only numbers), and `network-policy-check.sh` reports it.

Measured in CI (6.1b, 2026-12-07): 29 scrape targets, all up (the four services: gateway 1, the others 3 pods each
after the load test); latency histograms from all four; 26 rule groups; memory 846 Mi (Prometheus 337 Mi, Grafana
259 Mi + its two sidecars 77 + 76 Mi, the operator 26 Mi, kube-state-metrics 23 Mi, Alertmanager 21 Mi, two
config-reloaders 13–14 Mi). Grafana's limit is 512 Mi, its documented minimum: at 256 Mi it was OOM-killed on start
(PR #60). `obs-check.sh` fails if anything in the stack was ever killed for memory, and if any container (init
containers too) has no memory limit — the chart leaves Grafana's sidecars and the operator's config-reloaders
without one, so our values set them.

## Chaos Mesh (step 7.1, ADR 0018)
Phase 7 breaks things on purpose, and [Chaos Mesh](https://chaos-mesh.org) 2.8.8 is the tool for the faults that need
to reach inside a container (kill a pod, delay packets, burn CPU). **CI only**, in its own workflow `chaos`:
```bash
deploy/k3s/kind-up.sh && deploy/k3s/shop-up.sh
deploy/k3s/chaos-up.sh       # Chaos Mesh into the namespace chaos-mesh (values: chaos-mesh-values.yaml)
deploy/k3s/chaos-check.sh    # it kills an order pod and the shop recovers; it can't touch PostgreSQL
```
- **The one privileged namespace.** Its `chaos-daemon` (one per node) enters other containers' network and process
  namespaces, which only a privileged pod may do. So `chaos-mesh` is labelled `privileged`; every other namespace
  stays `restricted`.
- **Fenced in.** With `enableFilterNamespace`, Chaos Mesh only selects pods in namespaces annotated
  `chaos-mesh.org/inject=enabled` — and only `opspilot-apps` has it ([`deploy/k8s/namespaces.yaml`](../k8s/namespaces.yaml)).
  The database, Kafka, the monitoring and Kubernetes itself can't be hit, even by a wrong experiment.
  `chaos-check.sh` aims one at PostgreSQL to prove it.
- **No web UI** (`dashboard.create: false`): it could start any experiment, with no login of ours in front of it.
  No DNS server either (no DNS faults), one controller instead of three, no profiling endpoints.
- Its admission webhooks only check Chaos Mesh's own objects (`chaos-mesh.org`), never ordinary pods.
- **The scenarios** (step 7.2) are run by [`chaos/run.py`](../../chaos/README.md), in the same workflow after `chaos-check.sh`. It
  needs the observability stack too (`obs-up.sh` before `shop-up.sh`): every scenario's signal is a Prometheus query.
  And the shop with the lab's values (`SHOP_VALUES=deploy/helm/opspilot/values-chaos.yaml deploy/k3s/shop-up.sh`): a
  history of 300k old orders, without which C03 and C06 don't show (ADR 0020).

## The anomaly detector (step 8.4, ADR 0021)
Also **CI only**, in the `chaos` workflow, after Chaos Mesh:
```bash
deploy/k3s/detector-up.sh                      # build the image from this checkout, load it into the nodes, install
deploy/k3s/detector-report.sh chaos-results/detector   # after the scenarios: what it saw, events read back from Kafka
```
- `detector-up.sh` builds the image (~1 GB with PyTorch) and `kind load`s it: a pull request's image is never
  published, so the cluster can't pull it. The chart ([`deploy/helm/anomaly-detector`](../helm/anomaly-detector/))
  goes into `opspilot-agent`, closed by default like `opspilot-apps`; it may only be scraped by Prometheus and reach
  Prometheus and Kafka (whose own rule lists it). Ready means more than "up": a poll done, so all 60 queries answer
  in this cluster. Not "every service scored": that needs 10 minutes of complete data, and shoppers run only during a
  scenario; `/status` says which columns are empty (`emptyInNewestWindow`). Scoring the scenarios is step 8.5.
- `detector-report.sh` is a report, not a test: whether each scenario was detected, and how fast, is step 8.5's
  measurement. It fails only if the detector never polled or has events it couldn't deliver.

## The agent in the chaos lab (step 9.6, ADR 0027)
Also **CI only**, in the `chaos` workflow: the agent investigates what the detector raises.
```bash
deploy/k3s/agent-up.sh                                    # after the detector; AGENT_LLM_OFF=true unless grading
deploy/k3s/agent-report.sh chaos-results/agent chaos-results   # after the scenarios: every incident as it ended
(cd agent && uv run python grade.py --run ../chaos-results --out ../chaos-results/agent-grades)   # graded by ADR 0027
```
- Every chaos run installs it, with the model's kill switch on (no Gemini quota spent): each run proves it fits beside
  the shop, the observability stack, Chaos Mesh and the detector, and that the report and the grading work. Only the
  graded run, by hand, switches the model on.
- `agent-report.sh` waits (at most `AGENT_REPORT_WAIT`, 600 s) until 150 s after the last revert, every alert on
  `opspilot.incidents` read (the consumer group's lag) and, with a model, no incident still being investigated; then
  it saves each incident's whole state (`GET /api/incidents/{id}`), `/status`, `/metrics` and the log. It runs before
  `detector-report.sh`, so the detector's events include every alert the agent could have seen. It fails only if the
  agent doesn't answer.

## "Break it yourself" (step 12.7, ADR 0040)
Also **CI only**, in the `chaos` workflow: the Chaos API lets a logged-in visitor start one public fault at a time.
```bash
deploy/k3s/chaos-api-up.sh       # image from this checkout, chart, then 15 yes / no questions to Kubernetes about its permissions
deploy/k3s/chaos-api-check.sh    # refuses what it must, kills a pod through it, and a fault left behind is taken out
DEMO_USERS_PASSWORD=... deploy/k3s/live-check.sh out/   # the "live" button: the whole story in a real browser, the model on
```
- An ordinary run does the first two **after** its scenarios. A graded or remediate run doesn't install it: it takes out
  every fault it did not start itself.
- `live-check.sh` keeps shoppers going, waits until the detector can score every service (it needs 10 minutes of data), then
  runs `dashboard/live/break-it.live.ts` on the cluster's own page (below). The gateway of that run is built from the checkout
  (`chaos-lab.yml`).

## The Command Center's page (step 12.8, ADR 0041)
CI only, like the agent whose data it shows: in the `k8s` workflow, and in the `chaos` workflow's live run.
```bash
deploy/k3s/dashboard-up.sh              # image from this checkout, then its chart: http://localhost/ is the Command Center
deploy/k3s/dashboard-check.sh pictures/ # the page and its files, nothing else, live data beside it, every page in Chrome
```
- `DASHBOARD_VIA_ARGOCD=true` (the `k8s` workflow): Argo CD deploys the chart from GitHub, at the commit under test, and the
  check then starts a second pod by hand and waits for Argo CD to take it away again. Without it: Helm, from the checkout.
- `front-door-check.sh` expects a 404 on `/` only where the page is not installed.
