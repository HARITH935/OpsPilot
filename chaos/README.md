# Chaos

Phase 7's failure lab ([ADR 0018](../docs/adr/0018-phase7-foundations.md)). Each scenario breaks one thing in the
shop on purpose. The runner then checks that the break is visible in Prometheus and always undoes it. Last, it checks
that the shop takes orders again. Each scenario also records the right answer (the root cause and the fix). Phases 8–13
grade the anomaly detector and the agents against it.

The cluster only exists in CI (ADR 0009/0016), so the real runs happen in the `chaos` workflow
(`.github/workflows/chaos.yml`). On the laptop, use `--list`, `--dry-run` and the unit tests; they need no cluster.

## What one run does

```
start Locust shoppers (load: users, order list)  →  warm-up (load.warmup s, if set)
→  the signal must be quiet (≤ above), else nothing is injected
→ inject (in order)  →  the signal must rise above `above` within `within` seconds
→ leave the fault on for `duration` seconds
→ revert (always: also after an error, Ctrl+C or SIGTERM), in reverse order
→ wait until every Deployment / StatefulSet has settled, then one order must be CONFIRMED
→ stop the shoppers, rest (--cooldown)
```

While it waits, the runner logs the signal every 30 s; while the fault stays on, it notes the signal every 30 s
(`signal_during` in the result), and it always logs the value just before the fault (`signal_before`). So the CI
log shows the normal value next to the fault's, not just whether a line was crossed.
Just before the fault it also logs how many pods each touched Deployment has (`pods_before`): with the HPA at 3
pods, a leak is spread over 3 heaps and a slow Kafka reader has 2 helpers (ADR 0019).

With `--grafana URL` each fault is also marked on every dashboard: a red band, tagged `chaos` and `Cxx`, from the
moment it's injected to the moment it's reverted (Grafana's annotations API, as its admin, password from
`GRAFANA_ADMIN_PASSWORD`). The mark is a help for whoever reads the dashboards, not part of the test: if Grafana
doesn't answer, the runner logs it and carries on.

A scenario passes only if all of that happened. The result (times, signal values, errors) is printed, and with
`--results DIR` written as `DIR/Cxx.json`.

**Grading the anomaly detector** (step 8.5, [ADR 0023](../docs/adr/0023-grading-the-detector.md)):
`--warmup-at-least 720 --hold-at-least 420` makes every scenario shop at least 12 min before its fault (the
detector scores only after 10 min of complete data) and keep the fault in at least 7 min once it shows (the SLO rules
wait 5 min before they fire). A scenario's own longer warm-up or duration still wins; both values go into the result
(`warmup_seconds`, `held_seconds`), with the ground truth's `root_service` and (since 9.6) `category`. The `chaos`
workflow does this when run by hand with "grade" ticked: four clusters, three scenarios each, then
`ml/anomaly-detector/grade.py` and, for the agent's conclusions (step 9.6, [ADR 0027](../docs/adr/0027-grading-the-agent.md)),
`agent/grade.py`.

**Phase 10's acceptance** (step 10.6, [ADR 0032](../docs/adr/0032-executor-recovery-postmortem.md) addendum 2):
`--remediate` gives each fault a **stand-in for the admin** (`opspilot_chaos/remediation.py`). Every 30 s while the
fault is in, it reads the agent's incidents through the front door, logged in as the demo admin. On an incident this
fault started, it approves a plan that is one of the scenario's accepted remediations for its root service, rejects
any other, and approves at most one per fault. The fault then stays in until the agent's verdict on that incident
(recovered or not, at most `--watch-at-most` seconds, default 1800), so a recovery can only be the executor's doing.
The plan, the answers and the verdict go into the result's `remediation`. They never fail the run: whether the agent
fixed the fault is a result to report. The `chaos` workflow does this by hand with "remediate" ticked: one cluster
per scenario in `remediate_scenarios` (default C01, C05 and C07), the model on. For a fix plan (10.4c,
[ADR 0033](../docs/adr/0033-fix-pull-requests.md) addendum 1; C02, C03) the verdict is the sandbox's: the pull request
the executor opened goes into `remediation.pull_request` and the run's summary, for a human to review. Those clusters
run in the workflow's `remediate` job, whose token may push a branch and open a pull request; every other run's
token only reads.

**With a person in the shop** (step 12.9, [ADR 0047](../docs/adr/0047-the-lab-in-a-codespace.md)): `--until-repaired`
keeps each fault in until somebody has repaired it, for example by approving the agent's plan on the page, at most
`--watch-at-most` seconds. `--shop-has-shoppers` starts no shoppers, because the shop has some already.

**Ctrl+C takes the fault out**, says so, and ends with exit code 130. A `kill` and a closed terminal do the same. A
second Ctrl+C is ignored: it must not break into the undoing.

## The live lab: "Break it yourself" (step 12.7)

The same runner behind a small web service, the **Chaos API** ([ADR 0040](../docs/adr/0040-the-live-lab.md)), so that a
logged-in visitor of the dashboard can start a public scenario. On the CI cluster, or on one of your own in a
[Codespace](../.devcontainer/README.md).

```
GET  /api/chaos        what may be started, and the run that is going (or the last one): open to anyone
POST /api/chaos/runs   {"scenario": "C05"} → 202 and the run · 401 no login · 403 not public · 404 no such scenario
                       · 409 another fault is in · 429 one start per person and address every 10 minutes
```

A run is `checking` (is the shop calm?) → `broken` → `recovering` → `done` (or `failed`). The fault stays in until somebody
repairs it (an approved rollback) or its time is up (`FAULT_AT_MOST`, 20 min), and it always goes out: also when the pod
is stopped. While no run is going, the service looks every 30 s for anything a scenario could have left in the shop and
takes it out. **So never run `run.py` with a public scenario while it is installed:** it would take that run's fault
out. The four others it leaves alone.

In the cluster: `deploy/k3s/chaos-api-up.sh` (install, and its permissions checked), `chaos-api-check.sh` (a fault through
it, no browser or model; in every ordinary chaos run) and `live-check.sh` (the whole story in a real browser with the
model on; the workflow's "live" button).

## Commands (from this folder)

```bash
uv sync
uv run python run.py --list                      # the scenarios and their right answers
uv run python run.py --dry-run --all             # loads + checks every file, prints the plan, touches nothing
uv run pytest -q && uv run ruff check . && uv run ruff format --check .

# A real run (CI): the cluster in kubectl's current context with Chaos Mesh, Prometheus, the front door,
# and DEMO_USERS_PASSWORD in the environment for Locust's logged-in shoppers
uv run python run.py --scenario C11 C12 --prometheus http://localhost:9090 --shop http://localhost --results out/
# ... and marked on Grafana's dashboards (GRAFANA_ADMIN_PASSWORD in the environment, never on the command line)
uv run python run.py --scenario C11 --grafana http://localhost:13000 --prometheus http://localhost:9090 --shop http://localhost
# Phase 10's acceptance: the agent's plan answered as the demo admin, the fault in until its verdict (the agent with a model)
uv run python run.py --scenario C01 --remediate --warmup-at-least 720 --prometheus http://localhost:9090 --shop http://localhost --results out/
```

## Files

| File | What it does |
|---|---|
| `run.py` | The command line: `--list`, `--dry-run`, `--scenario`, `--all`, `--grafana`, `--warmup-at-least`, `--hold-at-least`, `--remediate`, `--until-repaired`, `--watch-at-most`, `--shop-has-shoppers`. Exit code 0 only if every scenario passed, 130 after Ctrl+C |
| `opspilot_chaos/live.py` | The live lab: one fault at a time, who may start one, "has somebody repaired it?", and the look for leftovers |
| `opspilot_chaos/api.py` | The live lab over HTTP (`uv run python -m opspilot_chaos.api`; needs `PROMETHEUS_URL` and a cluster) |
| `Dockerfile` | The Chaos API's image: only what the service needs, user 10001, no shell tools added |
| `opspilot_chaos/remediation.py` | Phase 10's acceptance: the stand-in for the admin (approves the scenario's remediation, rejects any other plan) and its client for the agent's incidents through the gateway |
| `scenarios/Cxx.yaml` | One scenario each, as data; the format is in [scenarios/README.md](scenarios/README.md) |
| `opspilot_chaos/scenario.py` | The scenario format as Pydantic models: a typo, an unknown category or two actions in one step is refused |
| `opspilot_chaos/safety.py` | The namespace fence: every target must be in `opspilot-apps` |
| `opspilot_chaos/runner.py` | The run above; records an undo step for each change it makes |
| `opspilot_chaos/cluster.py` | The Kubernetes calls: set / unset env vars on a Deployment, scale, create / delete Chaos Mesh objects, "has every rollout settled?" |
| `opspilot_chaos/prom.py` | One number from Prometheus (`/api/v1/query`) |
| `opspilot_chaos/grafana.py` | The fault's mark on the dashboards: `POST /api/annotations` at injection, `PATCH` its end time at revert |
| `opspilot_chaos/traffic.py` | Locust from `../loadgen` in the background, per scenario, in its own process group (stop ends all of it); the scenario's order list goes to it as `LOADGEN_ORDER_LIST_*` |
| `opspilot_chaos/shop.py` | One order through the front door, followed until CONFIRMED or CANCELLED |
| `tests/` | The runner against a fake cluster, a fake Prometheus, a fake Grafana and a fake clock; `grafana.py` against a small local web server. No cluster, runs in seconds |

## Safety: two fences

1. **Chaos Mesh itself** only acts on namespaces with the annotation `chaos-mesh.org/inject: enabled`, and only
   `opspilot-apps` has it (`deploy/k8s/namespaces.yaml`; proven by `deploy/k3s/chaos-check.sh`).
2. **The runner** refuses a scenario before touching anything if any `selector` names a namespace other than
   `opspilot-apps`, or has none. So `kube-system`, `argocd`, `opspilot-obs`, `opspilot-data` and the agent are
   off limits (CLAUDE.md §9).

The runner also never overwrites an env var whose value comes from a Secret (a password); such a scenario fails instead.

## How a fault goes in and comes out

- **`set_env`**: env vars set on the Deployment. They win over the chart's ConfigMap, the pod template changes, and
  Kubernetes rolls out a new revision, just like a bad release. Revert removes the new vars and puts old values back.
- **`scale`**: replicas changed; revert puts the old number back.
- **`chaos_mesh`**: a PodChaos / NetworkChaos / StressChaos object in the `chaos-mesh` namespace. Revert deletes it,
  and Chaos Mesh then removes the delay or the CPU load.

## Known gaps

- **Stock.** The ~3,450 items of the shop's own data sell out within minutes of steady traffic. In the lab every product
  but SKU-10 has a million (`LAB_STOCK` in `values-chaos.yaml`, ADR 0021); a shop without that setting would need restocking.
- **Argo CD (Phase 5).** Self-heal would undo a `set_env` injection. Handle it then: ignore container env in the
  diff, or pause sync during a run.
