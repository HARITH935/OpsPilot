# Agent

Investigates each `AnomalyDetected` the detector publishes and, by the end of Phase 9, names its root cause with cited
evidence (Part B §B5, [ADR 0024](../docs/adr/0024-phase9-foundations.md)). Python 3.11, FastAPI, LangGraph with
Postgres checkpoints, Kafka in and out.

**Steps 9.1–9.8 (this far):** the service and its first node, triage (9.1); the five read-only tool servers
(9.2, [mcp_servers/](mcp_servers/README.md)); the investigation without an LLM (9.3): the dependency graph, the root
candidates and evidence from five specialists, each piece with its exact query; the LLM's part (9.4): Gemini forms
hypotheses from that evidence, a second call reviews them, up to 3 targeted probes, and a root cause only when the
review supports it, every citation checked by code; each incident traced to Langfuse Cloud, and whole investigations
recorded in CI as cassettes that tests replay without a cluster or a model (9.5); graded on the chaos scenarios,
end to end from the detector's own alerts, with the lab's fault switches hidden from the tools (9.6,
[ADR 0027](../docs/adr/0027-grading-the-agent.md)). **The first graded run: 2 of 12 correct, target ≥ 8 missed**
([results](results/chaos-2026-12-16/README.md); why in known gap 7). General fixes since (9.7,
[ADR 0028](../docs/adr/0028-a-second-look.md)): up to 3 looks per incident, logs and traces before vs now, a reviewer
that names the strongest alternative and a probe in every look, categories that don't overlap. **The second graded
run: 3 of 12, target missed again** ([results](results/chaos-2026-12-17/README.md); known gap 7). Then (9.8,
[ADR 0030](../docs/adr/0030-an-alarm-after-healed.md)): an alarm after a "transient" conclusion starts a look, the token
budget per look. **The third graded run: 3 of 12, missed a third time** ([results](results/chaos-2026-12-18/README.md)).
Then (9.9, ADR 0035) "transient" only once the alarm's signals are back to normal: **3 of 12 again**
([results](results/chaos-2026-12-23/README.md)).
Then (9.10, [ADR 0039](../docs/adr/0039-now-against-before.md)): every metric now against before
the trouble, every rollout dated against the alarm. `factcheck.py` found the deciding fact of 10 of 12 scenarios in a
run with Gemini off. **The sixth graded run: 4 correct of the 9 scenarios that ran, missed; three were never tested**
([results](results/chaos-2026-12-25/README.md)). One miss (C09) was impossible to answer: known gap 11.
**Phase 9 closed 2026-12-25 with its target missed** (ADR 0039, addendum 5).

**Phase 10 (acting on a diagnosis):** a plan from rules with a risk score anyone can redo, and an admin's yes or no
through a LangGraph interrupt (10.1 + 10.2, [ADR 0031](../docs/adr/0031-plan-and-approval.md)); then the approved plan
carried out by the **executor**, a second pod and the only one allowed to change the shop, the shop's recovery checked
for 3 minutes, and a postmortem written from the incident's own fields (10.3 + 10.5,
[ADR 0032](../docs/adr/0032-executor-recovery-postmortem.md)). Before the acceptance run (10.6, addendum 1 and 2): a
scale gives one pod more than the autoscaler runs, the recovery check reads the SLOs over 2 minutes, and the incident's
REST answer names its plan's id. **The acceptance run: 2 of 3** ([results](results/remediate-2026-12-20/README.md),
addendum 3): C01 and C05 healthy again after an approved rollback; C07 not, as the agent planned a fix PR instead of the
scale. After it, an alarm that only repeats a fixed fault starts no look, and a look that reaches the executed plan
again hands the incident to a human. **Fix pull requests** (10.4, [ADR 0033](../docs/adr/0033-fix-pull-requests.md)):
an approved code or config fix is written by the model as search-and-replace edits against the files at the sandbox's
commit, tested by the executor in a sandbox Job that reaches nothing (the service's unit and web tests), written once
more if they fail, and a passed fix becomes a pull request that only a human merges. **Repair first**
([ADR 0043](../docs/adr/0043-repair-first.md)): a new revision that went out just before the alarms is rolled back before
anything else, and a dependency scaled to 0 is brought back. On 2026-12-29 ([results](results/remediate-2026-12-29/README.md))
C09 was repaired that way on a cluster; C07's rollback was planned but not answered, as the fault was too weak to show.
"It healed by itself" is believed once an incident: said again after the alarms came back, the new revision is undone too
([ADR 0045](../docs/adr/0045-healed-and-back-again.md)). That evening ([results](results/remediate-2026-12-29-evening/README.md)):
C02, C06, C07 and C10 repaired, C03 and C08 not; C03 then in a [second try](results/remediate-2026-12-29-c03-again/README.md).

```
opspilot.incidents ──► consumer ──► store: which incident? ──► LangGraph ──► checkpoint (Postgres)
  (AnomalyDetected)     (at least once)   (5-min de-duplication)        │
                                                                        ▼
  triage ─► dependency_analysis ─► metrics · logs · traces · k8s · changes ─► gather      opspilot.timeline
  (severity)  (Jaeger graph, failing     (in parallel, through the five MCP         │       ◄── AgentStepCompleted
               services, root candidates) tool servers in this pod)                 ▼
                         hypotheses ─► verifier ─┬─► conclude (diagnosed / escalated)
                         (Gemini)     (Gemini)   └─► probe (one tool call Gemini picks) ─► verifier
                                                     (once in every look, then while < 0.7; ≤ 3 per look)

  a look: the first alert · an alert from a service no look has seen · an alarm after a "transient" conclusion ·
          alarms 5 min past the last look (≤ 3 looks) · none for an alarm that only repeats a fault already fixed (10.6)

  conclude ─► plan ─► human_approval ─► ‖ execute ─► verify_recovery ─► postmortem      (Phase 10)
  (diagnosed) (rules)  (interrupt: an     (Remediator   (interrupt: healthy     (template)
                        admin's answer)    thread → the  3 min, within 10)
                                           executor pod)
                                          ‖ execute ─► verify_fix ─► postmortem          (a fix pull request, 10.4)
                                          (the fixer     (interrupt: the sandbox's tests;
                                           writes it)     failed once → execute again)

  Langfuse Cloud: one trace per incident ─ alert (root) ─ a span per node ─ its tool calls and model questions
```

| File | What it does |
|---|---|
| `app/state.py` | §B5.1's `IncidentState` as Pydantic models, plus `alerts`, `severity`, `status`; the `AnomalyDetected` envelope it reads |
| `app/triage.py` | severity from what the top signals say about customers (failing → SEV1, slowed or crashing → SEV2, only resources → SEV3; 3+ services → at least SEV2), the 5-minute rule for joining an incident |
| `app/store.py` | Postgres tables `agent_incidents` + `agent_alerts`: which incident an alert joins, and a redelivered alert lands where it did the first time; since 12.2 also the incident's summary row (the list's read model, keyset pagination); the same rules in memory for tests |
| `app/graph.py` | the LangGraph graph (above), one thread per incident, the checkpoint serializer with an allow-list of our classes; with a tracer, a span around every node |
| `app/dependencies.py` | who calls whom (Jaeger's links) as a NetworkX graph: the blast radius (BFS against the arrows) and the root candidates (the deepest failing services, on the graph's condensation: the saga's services call each other in a circle) |
| `app/investigation.py` | the investigation's nodes: dependency analysis, the five specialists' fixed queries → `Evidence` (exact query, one-line summary, the tool's answer), gather; when to look again (9.7, 9.8) and why, on the timeline; logs and traces for the last 5 minutes and the 15 before, each error "new" or "×N before" |
| `app/comparison.py` | 23 metrics for every service, now against the median before the trouble; what moved, ranked; the heap over 20 min (9.10, [ADR 0039](../docs/adr/0039-now-against-before.md)) |
| `app/signals.py`, `app/features.yaml` | each alarmed signal against its normal before the alarm (9.9, [ADR 0035](../docs/adr/0035-still-out-of-normal.md)): the detector's own PromQL (`features.yaml` is a copy of `ml/anomaly-detector/features.yaml`, kept equal by a test), two queries at the alarm's moment → back to normal, recovering, or still out of normal (rising / falling); `ongoing()`: the signals that keep "transient" off the table |
| `app/tools.py` | the agent's side of the tool servers: one MCP client per server, started on first use, callable from any thread; a failed call is an answer with the reason; `describe()` lists every tool as its server declares it (for the probe) |
| `app/llm.py` | Gemini through `google-genai` (temperature 0, a fixed seed, JSON-schema answers or one function call), behind the guardrails: the cache, the kill switch, the look's and the day's token budgets (Postgres tables `agent_llm_cache`, `agent_llm_usage`); each question a Langfuse generation; the cassette's model half (`LlmRecorder` in CI, `ReplayModel` in tests) |
| `app/tracing.py` | Langfuse Cloud through its SDK (OpenTelemetry underneath): the incident's trace (its id derived from the incident id), the alert's root, node spans, tool observations; nothing without the keys; `python -m app.tracing <incident>` reads a trace back (CI) |
| `app/reasoning.py` | the reasoning nodes: hypotheses, verifier (with the strongest alternative), probe, conclude; the code checks on every answer (cited ids exist, known service and an offered category, "unsure" never confident; since 9.9 no "transient" while an alarm signal is still out of normal) and the routes: a probe in every look, then ≤ 3, 25 steps per look; what a later look is told |
| `app/consumer.py` | one message → one step (the incident's list row and the cache follow every graph step, 12.6a); the Kafka loop (offset committed after the step is saved; database away → the same message again in 5 s; a bug → the loop stops, liveness fails, the pod restarts) |
| `app/timeline.py` | `AgentStepCompleted` on `opspilot.timeline`, best effort (the checkpoint is the record) |
| `app/graphql_api.py` | the incident history over GraphQL at `/graphql` (12.2, [ADR 0025](../docs/adr/0025-incident-history-graphql.md)): `incidents` (filters, cursor pages), `incident`, `serviceHealth`, `serviceLinks`; read-only, guarded, details through a DataLoader |
| `app/cache.py` | the control-plane cache behind GraphQL (12.3, [ADR 0027](../docs/adr/0027-the-control-plane-cache.md)): cache-aside on its own Redis (`REDIS_CONTROL_HOST`), keys + TTLs of Part B §B5.7, invalidated by the consumer after each write, fail-open; without the env var there is no cache |
| `app/health.py` | the shop's health right now (Prometheus' three SLO queries + Jaeger's links) for the Overview; "no data" is `null` |
| `app/facts.py` | two facts code reads in the evidence, before the plan's table (ADR 0043): a StatefulSet scaled to 0, and a new revision that is a suspect |
| `app/remediation.py` | the plan (10.1): those facts, then a table from the diagnosed category to one action, the risk score, the plan's id; the admin's question as a LangGraph `interrupt()` (10.2) |
| `app/execution.py` | after an admin's yes (10.3): the graph stops before `execute` (the approve request ends there), `execute` asks the executor, `verify_recovery` waits for the recovery verdict; for a fix pull request (10.4) `execute` writes the fix and starts the sandbox, `verify_fix` waits for its tests (one more attempt if they fail) |
| `app/executor_client.py` | the agent's side of the executor: an approved plan to `POST /actions`, the target's pods from `GET /targets/{name}`, a fix to `POST /fixes` and its test run from `GET /fixes/{id}` (`EXECUTOR_URL`, `EXECUTOR_TOKEN`) |
| `app/fixer.py` | writes a fix (10.4): the model picks ≤ 4 files from the service's list, reads them whole from GitHub at the sandbox's commit (`FIX_SOURCE_COMMIT`), answers with search-and-replace edits; each edit checked as the executor will (the service's `src/main` / `src/test` only), sent back once if it doesn't fit |
| `app/recovery.py` | the `Remediator` thread (every 15 s: carry out waiting plans, sample waiting recoveries, ask about waiting fixes) and the `RecoveryCheck`: pods ready, the SLOs, consumer lag ≤ 50; healthy 3 min → resolved, not within 10 → escalated; a fix's tests without an answer in 20 min count as failed |
| `app/embedding.py` | text → 768 numbers (11.1, [ADR 0034](../docs/adr/0034-incident-memory-and-rag.md)): `BgeEmbedder` (Hugging Face `BAAI/bge-base-en-v1.5` through sentence-transformers, CPU, loaded on first use from `EMBEDDING_MODEL_DIR`, baked into the image) and a `FakeEmbedder` (hashed words) for tests and the laptop |
| `app/memory.py` | the memory: pgvector tables `agent_incident_memory` + `agent_runbook_chunks`, cosine search (`<=>`), the rules for what is remembered (only an incident with an outcome: recovered, not recovered, rejected, no action; a fix pull request has none the agent sees), the runbooks cut at their `##` headings and indexed at start (only what changed), and the graph's `store_memory` step; fail-open, `MEMORY_ENABLED=false` turns it off; the same in Python for tests; since 11.2 also `recall_memory` (runbook sections + earlier incidents as `memory` evidence, between `gather` and `hypotheses`) |
| `app/memory_eval.py`, `memory_eval.py` | the offline check of the runbook search on recorded evidence (11.2): the scenario's own runbook first / in the top three; results in `results/memory-2026-12-21/` |
| `app/postmortem.py` | the postmortem as markdown from the incident's fields (timeline, root cause with its evidence, impact, fix, follow-ups): no model, the same every time |
| [`executor/`](executor/) | the executor's own small app (10.3), the agent's image started as `python -m executor.main` in its own pod: three actions on a named list of objects, a token, the same plan twice acts once; its own Kubernetes client with `patch`. Since 10.4 also `fixes.py` (a fix's files checked, then a ConfigMap and a sandbox Job in `opspilot-sandbox`, its state from the Job and the pod's log) and `github.py` (the pull request: a branch from the sandbox's commit, one commit, the label `opspilot-autofix`) |
| `app/main.py` | FastAPI: `/healthz/live`, `/healthz/ready`, `/metrics`, `/status`, `GET /api/incidents/{id}`, `POST /api/incidents/{id}/approve` and `/reject`, `POST /graphql`; starts the consumer and the Remediator; settings from the environment; JSON log lines |
| `app/grading.py`, `grade.py` | step 9.6's grading (ADR 0027): per scenario the incident holding the detector's first alert in the fault's window, as it ended; correct = diagnosed with the ground truth's service and category, every cited id in the evidence; the table on the chaos run's summary page. Not part of the service: run from a checkout |
| `Dockerfile`, [chart](../deploy/helm/agent/) | the image (Ubuntu, Python from uv, no pip) and its Helm chart in `opspilot-agent` |
| [`mcp_servers/`](mcp_servers/README.md) | the five MCP tool servers (prometheus, loki, jaeger, kubernetes, github), read-only, each answer ≤ 4 KB; started by the agent as child processes (9.2) |

## Choices worth knowing
- **One incident per fault, not per alarm.** An alert joins the incident whose alerts span a time within 5 minutes of
  it, from any service: one fault makes several services alarm (in 8.5's graded run, C11 alarmed order-service and
  api-gateway in the same poll), and the investigation needs them together. The graded run's 50 real alerts, in time order,
  become 18 incidents, not 50 (`tests/test_consumer.py`). The incident is named after its first alert's `incidentId`.
- **Severity from meaning, not from the score.** The score's distance from its line isn't calibrated (1× to 44,000×
  for similar faults in 8.5), "requests are failing" is.
- **At least once, counted once.** Kafka may deliver a message twice; the store (by `eventId`) and the graph state both
  recognise a seen alert. The Kafka offset is committed only after the step is saved.
- **The checkpoint may only create our own classes.** LangGraph still loads any class a checkpoint names (with a
  warning, to be blocked later); the serializer gets the explicit list, so a planted checkpoint can't make the agent
  build arbitrary objects (`tests/test_graph.py` shows the difference).
- **No password in our code.** The database login reaches libpq as `PGUSER` / `PGPASSWORD` from the `agent-db` Secret.
- **The model can't cite what isn't there.** Its answers must fit a JSON schema whose `root_service`, `category` and
  cited ids are lists of the incident's own services, the chaos scenarios' 11 categories and the evidence ids. Code
  checks again: an id that doesn't exist is removed, a hypothesis left without support is dropped, and only a
  "supported" verdict with confidence ≥ 0.7 makes a root cause; otherwise the incident is escalated with the reason.
- **A small free quota, guarded** (Gemini's free tier, `gemini-3.5-flash-lite`): an identical question is answered from
  the cache; `LLM_KILL_SWITCH=true` stops every call; 200 000 tokens per look (9.8; per incident until then), 3 000 000 a
  day; at most 3 looks per incident, each with at most 3 probes and 25 graph steps (9.7). In CI only one alert per run reaches the model (`agent-check.sh` runs with the switch on).
- **Every investigation can be replayed.** In CI the tools' HTTP answers and the model's answers are saved beside the
  alert and the incident: a cassette (`tests/data/cassettes/`). Replayed, the tool servers answer from it and a
  `ReplayModel` answers each question by its hash (system instruction, prompt, schema, tools): the same incident, no
  cluster, no quota. A prompt that changed is "not recorded", with the lines that differ. For that the prompt must not
  depend on the clock: Kubernetes and GitHub evidence shows "now (after the alert)", not the moment it was asked.
- **Tracing never holds an investigation up.** The SDK sends finished observations in the background; an unreachable
  Langfuse costs a log line, not an incident (`tests/test_tracing.py` points it at an address where nothing answers).
  What goes there is lab data: the tools give GitHub logins, never e-mail addresses, and no credentials.
- **Look again, compare with before, doubt once** (9.7, ADR 0028, after the first graded run). An incident gets a new
  look when its alarms go on or spread, told what the earlier looks concluded; the logs and traces show what is new
  since the 15 minutes before; the reviewer must name the strongest other explanation and every look runs one targeted
  check before it concludes. Each fix is a general rule, not a scenario's answer; a second graded run on the same 12
  scenarios is still weaker proof than the first, and both are reported.
- **Only the executor writes, and only what it is told** (10.3, ADR 0032). The agent's ServiceAccount stays read-only;
  the executor's Role names its objects one by one, its code checks the same list and each action's exact parameters,
  and it answers only the agent's pod, with a token. Each action marks the object it changed with the incident and the
  plan's id, so a retry finds it done. A rollback replaces the whole pod template (a merge would keep a setting only
  the bad revision added), a restart is a rolling one, and a scale raises the autoscaler's floor so the HPA doesn't
  take the pod away again five minutes later.
- **A fix is tested where it can reach nothing** (10.4, ADR 0033). The sandbox Job runs in `opspilot-sandbox`, whose
  NetworkPolicy allows nothing at all, with no ServiceAccount token, from an image that already holds every Maven
  dependency (`--offline`). The policy reaches a new pod a few seconds late on kind, so `run.sh` waits until the
  Kubernetes API's address refuses it before anything of the fix runs. Only the executor holds the GitHub token that can write, and nothing merges what it opens.
  The model never rewrites a whole file: it sends exact passages and their replacements, so an edit that doesn't fit
  fails before anything is tested.
- **"No LangChain"** (ADR 0024) means our code doesn't use LangChain's model or tool layers. LangGraph itself depends on
  `langchain-core` and brings `langsmith`, so both are installed; LangSmith tracing is off (`LANGSMITH_TRACING=false`).

## Known gaps
1. **Out-of-order catch-up can split an incident.** The detector keys its events by its own incident id, so they spread
   over 3 partitions. Live, they arrive in time order. Read back from a backlog (after a long restart), partitions
   interleave, and an alert can arrive before the one that would have bridged it to an incident: then two incidents
   overlap (graded run, cluster C07–C09: 5 instead of 4). Merging incidents is not built.
2. **One fault, two incidents, if it pauses.** An incident takes alerts within 5 minutes of its span; a fault whose
   alarms are 6 minutes apart (C10 in 8.5: 09:27 and 09:33) becomes two.
3. **A timeline step can be lost** if Kafka is away when it is published (counted in
   `agent_step_publish_failures_total`); the incident itself is not.
4. **One alert at a time.** An investigation (~30 tool calls, a few seconds) and the model's part (2-8 calls, minutes)
   run inside the Kafka loop, so the next alert waits. Fine at the detector's pace; `max.poll.interval.ms` is 30
   minutes so a slow round doesn't make Kafka drop the consumer.
5. **The model's judgement varies.** Three real calls on CI's recorded 9.3 incident (a planted alert after pods were
   killed and replaced, every service healthy again) gave "order-service, dependency_down, 0.85", and the first
   reviewer agreed. A careful engineer would say "transient". The reviewer's instructions were made more sceptical
   (general rules, not this case's answer); CI then said "transient, 0.85" twice and once "config_error, 0.75" on
   the same kind of scene; after 9.7 (a probe and a second review) "transient, 0.85" and "transient, 0.8". Temperature
   0 and a fixed seed don't make Gemini repeatable. One graded run (9.6) is one sample.
6. **A changed prompt retires every cassette.** That is the point (the replay can't quietly test something else), but
   the new answers have to come from a CI run: its artifact `investigation-recorded` is the new cassette.
7. **2 of 12 on the chaos scenarios** (graded run of 2026-12-16, [results](results/chaos-2026-12-16/README.md)): the
   right service 7 of 12, every citation real, the answer key hidden, but: categories that overlap (`config_error` vs
   `faulty_release`); one look at the first alert, when a building fault looks healed; false alarms before a fault
   opening the incident its alerts then join; a reviewer that agreed 22 times out of 22 (so 0 probes); 5 of 48 calls
   lost to a busy Gemini; 25 steps per incident, not per round. Each got a general fix in 9.7. The second graded run
   (2026-12-17, [results](results/chaos-2026-12-17/README.md)), on the same 12 scenarios: **3 of 12**, the right
   service 10 of 12, no call lost, 32 probes. The false alarms before a fault are still the largest loss (5 graded
   incidents), and C12's provider now reads as `config_error`. The third (2026-12-18,
   [results](results/chaos-2026-12-18/README.md)), after 9.8: **3 of 12** again, the right service 7 of 12;
   "transient" for a fault that builds is now the most common wrong answer (C02, C03, C04, C09). Phase 9 closed with
   the target missed (ADR 0030 addendum 2).

8. **The raised floor stays.** A scale raises the HPA's `minReplicas` and nothing lowers it again: the postmortem says
   to, and the next Helm upgrade resets it (ADR 0032).
9. **Eight of the nine faults that need a repair were repaired on a cluster at least once** (C01, C02, C03, C05, C06, C07, C09,
   C10; C04, C11 and C12 need none). C03 only in one of five tries. The ninth, C08, never: Kubernetes' autoscaler adds the pods before
   the agent's plan does, and the executor then refuses ([results](results/remediate-2026-12-30-c08/README.md)). At first 2 of 3 (10.6). The chaos workflow's "remediate" run, a script logged in as
   the demo admin standing in for the person who approves: C01 and C05 healthy again after a rollback; C07 never got
   the scale planned. Since then six more on 2026-12-29,
   C07 with a stronger fault (ADR 0044). An autoscaled service's scale is proven only
   by `deploy/k3s/executor-check.sh`. Mostly one sample per scenario.
   **False alarms can use up an incident's three looks before the real fault comes** (C08 on 2026-12-28 and 2026-12-29).
   A restart of the agent starts a recovery's 3 minutes over (they are kept in memory; the 10 minutes are not).
10. **A fix's sandbox runs no container tests** (10.4). Tests that need Docker (Testcontainers) are skipped, so a new
    migration (C03's fix) is compiled but never run against Postgres before the pull request; the pull request says
    so. A pull request opened with the workflow's token gets no CI until a human pushes to it. Each fix leaves its
    ConfigMap in `opspilot-sandbox` (the executor has no delete verb; the Job and its pod go after an hour). Not yet
    shown on a chaos scenario end to end (10.4c).
11. **A dependency with no pod can't be named** (graded run of 2026-12-25, C09). `root_service` may only be a name from
    `known_services()`, and Redis got there through the pods that exist. Scaled to 0 it was missing from the list, so the
    agent wrote "Redis is down" and had to blame inventory-service. Fixed for the shop's own workloads (ADR 0039
    addendum 4): "pods wanted" names them with 0 pods too. PostgreSQL and Kafka run in another namespace and still
    can't be named. The model still blamed inventory-service on 2026-12-28 and 2026-12-29, so the plan no longer depends on it (ADR 0043).

## Commands
```bash
uv sync && uv run pytest -q && uv run ruff check . && uv run ruff format --check .   # 526 tests; the 21 on Postgres + Redis skip here, 1 without the embedding model, and 2 without a `timeout` command (macOS)
uv run pytest -q tests/test_executor.py tests/test_execution.py   # the executor on a fake API; approve → execute → recovery → postmortem (10.3, 10.5)
uv run pytest -q tests/test_fixes.py tests/test_fixer.py   # fix pull requests (10.4): the executor's side, run.sh with a fake Maven; the fixer, approve → PR
uv run pytest -q tests/test_cassettes.py tests/test_tracing.py   # whole investigations replayed; tracing, all offline
uv run pytest -q tests/test_lab_hidden.py tests/test_grading.py  # the lab's switches hidden; the grading rules (9.6)
uv run pytest -q tests/test_memory.py   # the memory without a model or a database (11.1); with EMBEDDING_MODEL_DIR=<folder> + -m slow it loads the real model
uv run python grade.py --run <chaos-results folder> [--run ...] --out out/grades   # a chaos run's artifacts, graded
uv run uvicorn app.main:app --port 9000   # needs PG* pointing at a database and a Kafka (KAFKA_BOOTSTRAP_SERVERS)
deploy/k3s/agent-up.sh && deploy/k3s/agent-check.sh   # on a kind cluster with the shop (the k8s workflow does it)
deploy/k3s/executor-check.sh                          # the executor: RBAC, token, a real rollback, scale and restart (10.3)
deploy/k3s/sandbox-up.sh && SANDBOX=true deploy/k3s/agent-up.sh && deploy/k3s/sandbox-check.sh   # the fix sandbox (10.4)
deploy/k3s/mcp-check.sh                               # + the observability stack: every tool against the real systems
deploy/k3s/investigation-check.sh out/                # + after the load test: the agent investigates the real data
```
CI: `python-agent` (ci-python.yml) runs every test, the Postgres ones against Postgres 16 in a service container;
`images` builds and scans the image (and imports every tool server and the executor in it); `k8s` installs it on the
three-node cluster and runs `agent-check.sh` (kill switch on), `executor-check.sh`, `sandbox-check.sh` (10.4), `mcp-check.sh` and `investigation-check.sh` (the one alert that
reaches Gemini, with the repository secret `GEMINI_API_KEY`; with `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` it
reads the incident's trace back from Langfuse; its artifact `investigation-recorded` is a cassette). `chaos` installs it
in every lab cluster beside the detector (kill switch on, except in the graded run), saves its incidents with
`agent-report.sh` and grades them with `grade.py` (9.6).
8. **The list lags the investigation, with the cache.** The incident's row exists from `assign()`, but its facts
   (severity, services, root cause) are written, and the cache told, only when `run_alert` returns (consumer.py): a list
   page cached before an alert hides the new incident for the whole investigation (seconds, minutes with the model), and
   without the cache it shows the incident with no severity until the end. Found by 12.3b's first cluster run
   (`agent-check.sh` step 6 failed). Fixed in 12.6a (the row and the cache follow every graph step).
