# Agent

Investigates each `AnomalyDetected` the detector publishes and, by the end of Phase 9, names its root cause with cited
evidence (Part B §B5, [ADR 0024](../docs/adr/0024-phase9-foundations.md)). Python 3.11, FastAPI, LangGraph with
Postgres checkpoints, Kafka in and out.

**Steps 9.1–9.3 (this far):** the service and its first node, triage (9.1); the five read-only tool servers
(9.2, [mcp_servers/](mcp_servers/README.md)); the investigation without an LLM (9.3): the dependency graph, the root
candidates and evidence from five specialists, each piece with its exact query. No LLM yet (9.4).

```
opspilot.incidents ──► consumer ──► store: which incident? ──► LangGraph ──► checkpoint (Postgres)
  (AnomalyDetected)     (at least once)   (5-min de-duplication)        │
                                                                        ▼
  triage ─► dependency_analysis ─► metrics · logs · traces · k8s · changes ─► gather      opspilot.timeline
  (severity)  (Jaeger graph, failing     (in parallel, through the five MCP      (9.4 goes    ◄── AgentStepCompleted
               services, root candidates) tool servers in this pod)               on here)
```

| File | What it does |
|---|---|
| `app/state.py` | §B5.1's `IncidentState` as Pydantic models, plus `alerts`, `severity`, `status`; the `AnomalyDetected` envelope it reads |
| `app/triage.py` | severity from what the top signals say about customers (failing → SEV1, slowed or crashing → SEV2, only resources → SEV3; 3+ services → at least SEV2), the 5-minute rule for joining an incident |
| `app/store.py` | Postgres tables `agent_incidents` + `agent_alerts`: which incident an alert joins, and a redelivered alert lands where it did the first time; the same rules in memory for tests |
| `app/graph.py` | the LangGraph graph (above), one thread per incident, the checkpoint serializer with an allow-list of our classes |
| `app/dependencies.py` | who calls whom (Jaeger's links) as a NetworkX graph: the blast radius (BFS against the arrows) and the root candidates (the deepest failing services, on the graph's condensation: the saga's services call each other in a circle) |
| `app/investigation.py` | the investigation's nodes: dependency analysis, the five specialists' fixed queries → `Evidence` (exact query, one-line summary, the tool's answer), gather |
| `app/tools.py` | the agent's side of the tool servers: one MCP client per server, started on first use, callable from any thread; a failed call is an answer with the reason |
| `app/consumer.py` | one message → one step; the Kafka loop (offset committed after the step is saved; database away → the same message again in 5 s; a bug → the loop stops, liveness fails, the pod restarts) |
| `app/timeline.py` | `AgentStepCompleted` on `opspilot.timeline`, best effort (the checkpoint is the record) |
| `app/main.py` | FastAPI: `/healthz/live`, `/healthz/ready`, `/metrics`, `/status`, `GET /api/incidents/{id}`; settings from the environment; JSON log lines |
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
4. **One alert at a time.** An investigation (~30 tool calls, a few seconds) runs inside the Kafka loop, so the next
   alert waits for it. Fine at the detector's pace; Kafka would only give up on the consumer after 5 minutes.

## Commands
```bash
uv sync && uv run pytest -q && uv run ruff check . && uv run ruff format --check .   # 143 tests; the 8 on Postgres skip here
uv run uvicorn app.main:app --port 9000   # needs PG* pointing at a database and a Kafka (KAFKA_BOOTSTRAP_SERVERS)
deploy/k3s/agent-up.sh && deploy/k3s/agent-check.sh   # on a kind cluster with the shop (the k8s workflow does it)
deploy/k3s/mcp-check.sh                               # + the observability stack: every tool against the real systems
deploy/k3s/investigation-check.sh out/                # + after the load test: the agent investigates the real data
```
CI: `python-agent` (ci-python.yml) runs every test, the Postgres ones against Postgres 16 in a service container;
`images` builds and scans the image (and imports every tool server in it); `k8s` installs it on the three-node
cluster and runs `agent-check.sh` and `mcp-check.sh`.
