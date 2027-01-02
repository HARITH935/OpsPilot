# OpsPilot

> When a microservice breaks, OpsPilot notices it with deep learning, investigates it with AI agents, and proposes a
> fix that runs only after a human approves it.

**[Try it in your browser](https://harith935.github.io/OpsPilot/)** (no login) · [Results](#results) ·
[Run it](#run-locally) · [Design decisions](docs/adr/README.md)

[![ci-java](https://github.com/HARITH935/OpsPilot/actions/workflows/ci-java.yml/badge.svg?branch=main)](https://github.com/HARITH935/OpsPilot/actions/workflows/ci-java.yml)
[![ci-python](https://github.com/HARITH935/OpsPilot/actions/workflows/ci-python.yml/badge.svg?branch=main)](https://github.com/HARITH935/OpsPilot/actions/workflows/ci-python.yml)
[![k8s](https://github.com/HARITH935/OpsPilot/actions/workflows/k8s.yml/badge.svg?branch=main)](https://github.com/HARITH935/OpsPilot/actions/workflows/k8s.yml)

[![Two browser tabs: in the shop an order has failed; OpsPilot names a bad release as the cause and asks before it goes back to the old version](docs/images/shop-and-opspilot.png)](https://harith935.github.io/OpsPilot/)

*The demo, in two browser tabs. Left, the shop: an order fails after a bad release. Right, OpsPilot has found the cause and
waits for a person's yes. The shop is a pretend one. OpsPilot's side replays a real test run, in which its first answer was
wrong and its second one right.*

**How to try it:** press **Take the tour** on the first page. Or on your own: order something in the shop, start the replay
in OpsPilot, order again and watch it fail, then answer OpsPilot's two questions. After that, ordering works again.

## The problem
When something breaks in a system of many services, the alarm rarely says what is wrong. An engineer compares metrics,
logs, traces and recent releases by hand, while customers wait. OpsPilot automates that search and prepares the fix, but
leaves the decision to a person.

It has two halves: a small online shop that gets broken on purpose, and the system that watches and repairs it.

## How it works
```mermaid
flowchart LR
  subgraph shop["The shop (Java, Spring Boot)"]
    GW[API gateway] --> SVC[order · inventory · payment]
    SVC <--> K[(Kafka)]
    SVC --> DB[(PostgreSQL · Redis)]
  end
  CH[Chaos lab<br/>12 known faults] -. breaks .-> shop
  shop -- metrics, logs, traces --> OBS[Prometheus · Loki · Jaeger]
  OBS --> DET["1 · Detect<br/>LSTM autoencoder"]
  DET -- alarm --> AG["2 · Diagnose<br/>LangGraph agents"]
  AG -- read-only tools --> OBS
  AG --> PLAN["3 · Plan<br/>rules + risk score"]
  PLAN --> HUMAN{"4 · An admin<br/>approves?"}
  HUMAN -- yes --> EX["5 · Executor<br/>rollback · restart · scale · fix PR"]
  EX --> shop
```

1. **Detect.** An LSTM autoencoder per service learns what normal looks like and raises an alarm when the numbers stop
   fitting.
2. **Diagnose.** Code gathers the evidence with fixed queries. The language model only reasons over it, and every claim
   must cite evidence that exists. A second model call looks for a better explanation.
3. **Plan.** Rules turn the cause into one action with a risk score. No model is involved here. If a new version came just
   before the trouble, it is rolled back first (new on 28 December, so the results below are from before it).
4. **Approve.** Nothing happens until an admin says yes.
5. **Act and check.** A separate executor, the only part allowed to change the shop, carries the plan out. The shop must
   then stay healthy for 3 minutes. Code fixes are tested in a sandbox without network access and become a pull request
   that only a human can merge.

[![A recorded incident: the cause, the evidence it cites and the grader's verdict](docs/images/incident-c01.png)](https://harith935.github.io/OpsPilot/opspilot/#/incidents/7bd38694-849b-423e-a21e-a389a3aaa1d9)

*A recorded incident from a CI run. payment-service was released with a typo in its database address. The alarm came 68 s
later, the agent named the cause 11 s after that, and once the rollback was approved the shop was judged healthy again
290 s after the fault. In this test a script played the admin.*

## Results
Measured on 12 faults with known causes, injected into a three-node Kubernetes cluster that CI builds from nothing. The
targets were set before the runs. Two were met; the three about diagnosing and fixing were missed.

| | Target | Result | |
|---|---|---|---|
| Faults detected | at least 10 of 12 | **12 of 12**, median 77 s ([run](ml/anomaly-detector/results/model-v2-chaos-2026-12-23/README.md)). Ordinary alert rules in the same run: 3 of 12 | met |
| False alarms on a normal day the model never saw | under 5 % of the time | **1.57 %** ([run](ml/anomaly-detector/results/model-v2-day5-2026-12-23/README.md)); the first model missed this target | met |
| Right cause: service **and** kind of fault | at least 8 of 12 | **4 of the 9 that ran** ([run](agent/results/chaos-2026-12-25/README.md)); earlier valid runs 2, 3, 3 and 3 of 12 | **missed** |
| Healthy again after an approved plan | 3 of 3 | **2 of 3** ([run](agent/results/remediate-2026-12-20/README.md)) | **missed** |
| A tested fix pull request opened | 2 of 2 | **0 of 2**, in each of three tries ([last run](agent/results/remediate-2026-12-25/README.md)) | **missed** |

What the table doesn't show:
- **Detection has a weak spot:** before 8 of the 12 faults an alarm had already come in the last 5 minutes, half of them from
  a cluster that had only just started.
- **The agent does not invent evidence:** all 127 sources it cited in the last graded run exist. It named the right service
  in 7 of 9 cases; most of its mistakes are about the kind of fault.
- **Why diagnosis missed its target:** of the last five misses, one was a bug on our side, one was a matter of when the
  agent looked, two were facts it had in front of it and did not use, and one was a mix. The bug and the timing have been
  repaired, but no graded run has been made since ([ADR 0039](docs/adr/0039-now-against-before.md)).

**The whole story was also played live once.** On 28 December a visitor pressed "Break it yourself" on the CI cluster.
OpsPilot noticed 70 seconds later, an admin approved the rollback on the page, and the shop was healthy again 7 min 41 s
after the press. A script played both people, and it was the third try ([step by step](docs/adr/0040-the-live-lab.md#the-proof)).

The shop itself is tested too: with all 8 service pods killed at once, orders went through again after 54 s. More in
[what was shown, and by which run](docs/PROOF.md); a benchmark
of repeated runs is planned, and its [report](evals/RESULTS.md) so far holds only trial runs and one cut short by the free quota.

## What it is not
There is no permanent server. The whole platform runs on Kubernetes inside CI, and the public page replays what was
recorded there ([why](docs/adr/0016-publish-without-a-cloud-vm.md)). The shop beside it is a pretend one: its orders stay in
your browser (the real one [runs on your computer](#run-locally)). The project has never handled real customers.

## Tech stack
| Part | Built with |
|---|---|
| Shop | Java 21, Spring Boot 4, Kafka (order saga, transactional outbox), PostgreSQL, Redis |
| Platform | Kubernetes, Helm, Argo CD, Traefik, GitHub Actions, Chaos Mesh |
| Observability | OpenTelemetry, Prometheus, Grafana, Loki, Jaeger |
| Detection | PyTorch, MLflow, FastAPI |
| Agents | Python, LangGraph, MCP tool servers, Gemini (free tier), pgvector, Langfuse |
| Both websites | React 19, TypeScript, Tailwind, GraphQL |

## Run locally
**The recorded incidents (only Node.js 22.12 or newer, about a minute):**
```bash
git clone https://github.com/HARITH935/OpsPilot.git && cd OpsPilot/dashboard
npm ci && VITE_REPLAY=true npm run dev      # then open http://localhost:5173
```
Both websites side by side, as on the public page: [deskbasket/README.md](deskbasket/README.md#with-opspilot-beside-it).

**The shop (Docker, about 1.6 GB of memory).** Run from the repo root:
```bash
# 1. a settings file with a random password for each entry (keeps the one you have)
test -e deploy/docker/.env || awk '/=change-me$/{c="openssl rand -hex 16"; c|getline p; close(c); sub(/change-me$/,p)}1' \
  deploy/docker/.env.example > deploy/docker/.env

# 2. build and start everything, and wait until it is healthy
docker compose -f deploy/docker/docker-compose.yml --profile apps up -d --build --wait

# 3. place an order, then use the orderId it returns: it is CONFIRMED after about 3 s
curl -X POST localhost:8080/api/orders -H 'Content-Type: application/json' \
  -d '{"customerId":"c-1","items":[{"sku":"SKU-1","qty":2}]}'
curl localhost:8080/api/orders/PASTE-THE-ORDER-ID

# 4. stop (keeps the data)
docker compose -f deploy/docker/docker-compose.yml --profile apps down
```

From `git clone` to the first confirmed order, both parts take GitHub's machine 2 min 18 s: [`quick-start`](.github/workflows/quick-start.yml)
runs exactly these lines. At home, add the first download: 1.1 GB, about 3 minutes at 50 Mbit/s.

Shorter: `make up` does steps 1 and 2, `make down` step 4 ([all commands](deploy/docker/README.md#the-short-way-make)).

**The same shop with its website (also Node.js 22.18 or newer):**
```bash
make up && make web       # then open http://localhost:8080/ and take the tour
```
It looks like the public page, but the orders are real ones in the real services. `make bad-release` puts a bad version of
the order service in its place, and 3 in 10 orders really fail, until `make rollback`. OpsPilot's side stays a replay here.
GitHub's machine plays [the whole story](deskbasket/tests/real.spec.ts) in a browser on every change.

Detection, the agents and the chaos lab need the Kubernetes cluster, which is too big for most laptops: they run in CI
([`chaos`](.github/workflows/chaos.yml)). Single services, a local cluster, and Grafana on your machine: [docs/RUNNING.md](docs/RUNNING.md).

## Repository layout
| Path | What's inside |
|---|---|
| [`services/`](services/README.md) | The shop: API gateway, order, inventory, payment |
| [`ml/anomaly-detector/`](ml/anomaly-detector/README.md) | The detector: data, training, serving, grading |
| [`agent/`](agent/README.md) | The agents, their tool servers, the executor, graded results |
| [`dashboard/`](dashboard/README.md) | The Command Center |
| [`deskbasket/`](deskbasket/README.md) | DeskBasket, the shop's own website, and the demo's first page with the tour |
| [`chaos/`](chaos/README.md) | The 12 faults and the runner that injects and reverts them |
| [`evals/`](evals/README.md) | The benchmark harness and its results |
| [`loadgen/`](loadgen/README.md), [`e2e/`](e2e/README.md) | Locust traffic; end-to-end tests of the whole shop |
| [`deploy/`](deploy/k3s/README.md) | Docker Compose, Helm charts, Argo CD, cluster scripts |
| [`docs/`](docs/PROGRESS.md) | Progress, [decisions](docs/adr/README.md), [runbooks](docs/runbooks/README.md), [proof](docs/PROOF.md) |
