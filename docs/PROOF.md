# What was shown, and by which run

Each claim about the platform, the test or script that shows it, and the number it gave. Detection, diagnosis and
remediation have their own pages, linked in the [README](../README.md#results).

## What Phase 2 can do
| | Shown by | Result (real runs, 2026-11-04) |
|---|---|---|
| A payment fails → the order is cancelled and its stock restored | `e2e/` `test_saga.py` | `CANCELLED PAYMENT_FAILED`, stock exactly as before |
| The same Kafka event twice → handled once | `e2e/` `test_duplicates.py` | a real `StockReserved` sent again: one payment, nothing changed |
| Too many requests → 429 with `Retry-After`, counted | [`loadgen/`](../loadgen/README.md) (40 shoppers, 30 s) | 1092 requests, 165 × 429, all correct; `gateway_ratelimit_rejected_total` +165 |
| A service down → its circuit opens, then closes again | `e2e/` `test_resilience.py` | 503 + `Retry-After` in under 0.1 s, closed again once the service is back |
| A struggling payment provider (50% errors) | [payment-service](../services/payment-service/README.md#protection-around-the-provider) | 37 of 40 orders confirmed thanks to retries ([ADR 0007](adr/0007-provider-breaker-judges-payments.md)) |

## What Phase 3 can do
| | Shown by | Result (real runs, 2026-11-04 … 09) |
|---|---|---|
| The whole shop with one command, no JDK | [deploy/docker](../deploy/docker/README.md#the-shop-profile-apps) (`--profile apps up -d --build --wait`) | from nothing to everything healthy in 47 s; 1.6 GB; order `CONFIRMED` |
| Small, safe images for two chips | [services/Dockerfile](../services/Dockerfile), [ADR 0008](adr/0008-phase3-foundations.md) | 176 MB, our code a 100 kB layer; user 10001, read-only, no Linux capabilities; amd64 + arm64 |
| Every PR checked before it can be merged | [CI](#checks-on-every-pull-request-ci): 5 required checks | a deliberately broken test → ❌ and merge BLOCKED; docs-only PR → checks skipped, mergeable |
| No image with a known HIGH / CRITICAL hole is published | `images` (Trivy) | first scan found 3 (`apt`, `lz4-java`, `snappy-java`), fixed; now 0 findings in all 442 checked parts |
| The end-to-end tests on a clean machine | `e2e` in CI | 6 of 6 on GitHub's runner in 3.4 min (images built 73 s, tests 127 s) |
| Images ready for Kubernetes | GHCR (public) | `ghcr.io/harith935/opspilot-<service>:sha-<commit>`; pulled on an arm64 Mac without login, started, `UP` |

## What Phase 4 can do
All in CI, on a three-node kind cluster built from nothing on every run (`k8s`, about 15 min):
| | Shown by | Result (real runs, 2026-11-12 … 13) |
|---|---|---|
| The whole shop on Kubernetes with one command | [`shop-up.sh`](../deploy/k3s/README.md) + every chart's `helm test` | 40 checks green; an order through the gateway `CONFIRMED` after ~3 s |
| Customers come in through one front door only | [`front-door-check.sh`](../deploy/k3s/front-door-check.sh) (Traefik + Gateway API) | `/api` reaches the shop, `/actuator/*` and anything else 404; the gateway counts the client's real address, not a faked one |
| Nothing talks to anything it doesn't need | [`network-policy-check.sh`](../deploy/k3s/network-policy-check.sh) | an intruder pod reaches none of the 5 shop ports; payment-service can't reach Redis or order-service |
| More pods under load | [`hpa-check.sh`](../deploy/k3s/hpa-check.sh) (60 Locust shoppers, 4 min) | order, inventory and payment each reached 3 pods (their ceiling) and held it; 13,845 requests, only correct 429s; afterwards 0 orders left PENDING or TIMEOUT-cancelled |
| Killed pods come back | [`pod-kill-check.sh`](../deploy/k3s/pod-kill-check.sh) | all 8 service pods killed at once: new ones Ready in 46–48 s, orders `CONFIRMED` again after 54 s; PostgreSQL + Kafka + Redis killed at once: back in 196 / 26 / 5 s, orders again after 199 s |
| The checks can fail | throwaway PRs, closed unmerged | every payment failing (#46), no `/api` route (#49), no trusted-proxy list (#50), a service that never comes back (#56): each turned `k8s` red |

## What Phase 6 can do
Proven in CI on the three-node cluster (`k8s`) and, for the laptop version, in Docker Compose (`e2e`):
| | Shown by | Result (real runs, 2026-12-08) |
|---|---|---|
| One order = one trace, across Kafka | [`obs-check.sh`](../deploy/k3s/obs-check.sh), Jaeger | 79 spans through api-gateway, order, inventory and payment in one trace (the outbox carries the trace, step 6.3) |
| Logs searchable by `trace_id` | Loki | that trace id found 6 log lines from order, inventory and payment |
| Business metrics | Prometheus | `saga_orders_total` counted 955 confirmed orders; outbox backlog reported by all three services |
| Dashboards as code, all live | Grafana, [6 dashboards](../deploy/helm/monitoring/dashboards) | 48 of 48 panel queries returned data |
| SLO alerts that fire when they should, and only then | promtool unit tests ([rules](../deploy/helm/monitoring/rules/slo.rules.yaml)) | 4 of 4: p95 > 300 ms, errors > 1%, slow sagas fire after 5 min; health checks, 429s and a 0.5% slow tail don't |
| Rate-limited requests visible in Grafana | a burst of 30 requests | 20 refused with 429, counted in `gateway_ratelimit_rejected_total` |
| The same stack on the laptop | [`deploy/docker/obs-check.sh`](../deploy/docker/obs-check.sh) in `e2e` | an order followed through metrics, trace and logs; Grafana's dashboards and Kafka numbers |

## What Phase 7 can do
A failure lab with known answers, in CI (`chaos`: the three-node cluster, a year of old orders, the observability stack
and Chaos Mesh, ~50 min for all 12):
| | Shown by | Result (`main`, [run 48541851563](https://github.com/HARITH935/OpsPilot/actions/runs/48541851563), 2026-12-10) |
|---|---|---|
| 12 failures on demand, each with its ground truth | [`chaos/scenarios/`](../chaos/scenarios) C01–C12, [`run.py`](../chaos/README.md) | 12 of 12 passed: each signal quiet before, then crossed its line 5–165 s after the injection |
| Every fault undone, always | the runner's revert (in a `finally`, also when a scenario fails) | 12 of 12 reverted; afterwards an order `CONFIRMED` again within 1–98 s |
| Each fault visible in Grafana | annotations on all 6 dashboards | 12 red bands from injection to revert (35–225 s), read back from Grafana's API |
| Can't hit what it mustn't | [`chaos-check.sh`](../deploy/k3s/chaos-check.sh) | a pod kill aimed at `opspilot-data` does nothing; Chaos Mesh only reaches `opspilot-apps` |
| What to do when it happens | [runbooks](runbooks) C01–C12 | what you see, where to look, how to confirm, the fix, and what not to do |

## What Phase 12 can do
The page and the live lab, on the CI cluster with the language model on (`chaos` workflow, "live", started by hand):
| | Shown by | Result ([run 52292818806](https://github.com/HARITH935/OpsPilot/actions/runs/52292818806), 2026-12-28) |
|---|---|---|
| A visitor breaks the shop, OpsPilot finds the cause, an admin approves the fix on the page, the shop recovers | [`break-it.live.ts`](../dashboard/live/break-it.live.ts) in a real browser | noticed after 70 s, approved after 4 min 11 s, healthy again after 7 min 41 s ([every step](adr/0040-the-live-lab.md#the-proof)). A script plays both people, logged in as demo users |
| Nobody does more than they may | the same test | without a login the button is locked and the server answers 401; a second fault at the same time 409; a visitor sees "only an admin can approve"; a second start within 10 minutes is refused |
| A fault always goes out again | [`chaos-api-check.sh`](../deploy/k3s/chaos-api-check.sh) in every ordinary `chaos` run | a pod killed through the service, over after 40 s; a fault left in the shop by hand, taken out after 16 s. No browser and no model needed ([run](https://github.com/HARITH935/OpsPilot/actions/runs/52295266806)) |
| The page itself runs on the cluster | [`dashboard-check.sh`](../deploy/k3s/dashboard-check.sh) in `k8s` | deployed by Argo CD, which put a change made by hand back; every page opened in Chrome on a laptop's and a phone's screen ([run](https://github.com/HARITH935/OpsPilot/actions/runs/52295266106)) |

## Checks on every pull request (CI)
GitHub Actions runs these on every PR to `main` and every push to `main`; a PR can only be merged when they pass:
| Check | Runs | When |
|---|---|---|
| `java-verify` ([ci-java.yml](../.github/workflows/ci-java.yml)) | `./mvnw verify` in `services/`: all modules, all tests (Testcontainers on the runner's Docker) | `services/` changed |
| `python-loadgen` ([ci-python.yml](../.github/workflows/ci-python.yml)) | `ruff check`, `ruff format --check`, `pytest` in `loadgen/` | `loadgen/` changed |
| `python-e2e` ([ci-python.yml](../.github/workflows/ci-python.yml)) | `ruff check`, `ruff format --check` in `e2e/` | `e2e/` changed |
| `python-chaos` ([ci-python.yml](../.github/workflows/ci-python.yml)) | `ruff check`, `ruff format --check`, `pytest` in `chaos/` (the runner against a fake cluster), and every scenario file loads and stays inside `opspilot-apps` | `chaos/` changed |
| `python-ml` ([ci-python.yml](../.github/workflows/ci-python.yml)) | `ruff check`, `ruff format --check`, `pytest` in `ml/anomaly-detector/` (the export against a stand-in Prometheus), and the feature file loads (`export.py --list`) | `ml/` changed |
| `images` ([images.yml](../.github/workflows/images.yml)) | the four images for amd64 + arm64, scanned by Trivy (HIGH / CRITICAL fail) | `services/` changed |
| `e2e` ([e2e.yml](../.github/workflows/e2e.yml)) | the whole shop in Docker Compose on the runner, then the [end-to-end tests](../e2e/README.md), then the shop again with the observability stack ([`obs-check.sh`](../deploy/docker/obs-check.sh)) | `services/`, `e2e/`, `deploy/docker/` or `deploy/helm/monitoring/` changed |
| `browser` ([e2e.yml](../.github/workflows/e2e.yml)) | `make up` and `make web`, then [a customer's whole story](../deskbasket/tests/real.spec.ts) in a browser: orders, a real bad release, the rollback, and not one order lost or made twice. Keeps a picture of each step | `services/`, `deploy/docker/`, `deskbasket/` or `dashboard/` changed |
| `k8s` ([k8s.yml](../.github/workflows/k8s.yml)) | a **three-node** kind cluster on the runner, the whole shop installed with [`kind-up.sh` + `shop-up.sh`](../deploy/k3s/README.md), every chart's `helm test`, an order through the front door, the network rules, killed pods coming back, the HPAs under Locust load, pods only on the workers, Pod Security "restricted" clean; the SLO alert rules' unit tests (promtool); the observability stack: metrics, one order's trace and logs, every dashboard panel with data | `deploy/helm/`, `deploy/k3s/`, `deploy/k8s/` or `loadgen/` changed |
| `chaos` ([chaos.yml](../.github/workflows/chaos.yml)) | the same three-node cluster and shop, plus [Chaos Mesh](../deploy/k3s/README.md#chaos-mesh-step-71-adr-0018): it kills an order pod and the shop recovers, and it can't touch anything outside `opspilot-apps`; then the observability stack and the [chaos scenarios](../chaos/README.md) under Locust traffic: each injected, seen in Prometheus, reverted, and the shop takes orders again (Phase 7). A PR runs C11 + the scenarios it changes; `main` and the button run all. Each cluster's steps are in [chaos-lab.yml](../.github/workflows/chaos-lab.yml); the remediate button's clusters (Phase 10) get a token that may also open a fix's pull request | `chaos/`, `deploy/k3s/chaos-*`, `deploy/k8s/` changed; or by hand |
| `normal-traffic` ([normal-traffic.yml](../.github/workflows/normal-traffic.yml)) | the chaos lab's cluster without Chaos Mesh, a slice of the [daily load](../loadgen/README.md#the-daily-load-dailypy), then every [feature](../ml/anomaly-detector/README.md) exported from Prometheus to CSV.gz (Phase 8's training data). A PR runs 24 min at the day's peak and fails if a feature has no data; the button runs one day as 5 parallel 5 h segments. Not a required check | the features, the export, the daily load or `values-chaos.yaml` changed; or by hand |

On `main`, the job `publish` builds and scans the same way and then pushes the images to GHCR (public):
`ghcr.io/harith935/opspilot-<service>:sha-<short commit>` ([details](../services/README.md#container-images)).

A check whose folder didn't change is *skipped*, which counts as passed, so a docs-only PR isn't held up. On pushes to
`main`, `ci-java` and `ci-python` always run everything; `images` / `publish`, `e2e` and `k8s` run when their folders changed.
The workflows may only read the repo (only `publish` may write packages), and every action is pinned to a full commit.
