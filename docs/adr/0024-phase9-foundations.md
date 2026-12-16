# ADR 0024 — Phase 9 foundations: evidence by code, the LLM to reason, tools over MCP, a free LLM budget

- **Status:** Accepted (Harith, 2026-12-14: "LLM-light", "Langfuse Cloud, free plan", "Direct SDKs", "Inside the
  agent's pod")
- **Date:** 2026-12-14
- **Changes:** Part B §B5.2 (the specialists' ReAct loops), §B5.3 (where the MCP servers run); the tech stack's
  "Langfuse" is Langfuse Cloud, not self-hosted

## Context
Phase 9 builds the agent of Part B §B5: an `AnomalyDetected` comes in on `opspilot.incidents`, the agent investigates
(metrics, logs, traces, Kubernetes state, recent changes), builds the service dependency graph, forms and checks
root-cause hypotheses, and ends with a root cause backed by cited evidence. Acceptance: the right root cause with
cited evidence on ≥ 8 of the 12 chaos scenarios.

What constrains it:
1. **The LLM budget.** No card, no money (ADR 0016), so Gemini's free tier. Its limits are per Google project and per
   model, and they are small: published figures range from ~20 requests a day for the strongest Flash model to ~500
   for Flash-Lite (Google's own page only points to AI Studio's view of each project). B5.2 lets each of the five
   specialists run a ReAct loop of up to 5 tool calls: ~30+ LLM calls per incident, ~400 for one run of the 12
   scenarios: more than a free day.
2. **Where it runs.** Like the detector (ADR 0021 decision 9): on the three-node kind cluster in CI, next to the chaos
   scenarios. The laptop can't hold the cluster. The CI cluster is near its memory limit with the shop, the
   observability stack (Prometheus, Loki, Jaeger, Grafana), Chaos Mesh and the detector.
3. **Langfuse** (the tech stack's LLM tracing) self-hosted is six parts, ClickHouse alone ~8 GB: not on that cluster.
4. **LangChain's MCP support** was just rewritten and is in beta; its Gemini integration is another package on top.

## Decision
1. **LLM-light: code gathers the evidence, the LLM reasons over it.** Each specialist (metrics, logs, traces, k8s,
   changes) runs a **fixed set of queries** chosen by code for the alerting service and its neighbours (the model's
   top signals, error logs, error traces, pod restarts and events, the Deployments' recent revisions) and turns each
   answer into an `Evidence` item that records the exact query. The dependency graph and blast radius are plain code
   (NetworkX over Jaeger's dependencies, BFS + walking upstream to the deepest failing service, B5.2). The LLM is
   called only to **form hypotheses** from the evidence, to **verify** them (each claim must cite an evidence item,
   B5.2's reflection), and, when confidence stays below 0.7, to **pick one targeted probe** from the same tools
   (function calling, at most 3 rounds). ~3–6 LLM calls per incident, ~60 per 12-scenario run.
2. **Gemini through Google's own SDK (`google-genai`), the graph in LangGraph, tools through the official `mcp` SDK.
   No LangChain.** Fewer packages, nothing in beta, every model call and tool call visible in our own code.
   `GEMINI_MODEL` from the environment (the free model with the most requests a day on Harith's project, read in AI
   Studio), `GEMINI_API_KEY` as a GitHub secret (CI) / Kubernetes Secret (cluster), never in Git.
3. **The five MCP servers run inside the agent's pod**, started by the agent as child processes and spoken to over
   real MCP (stdio): prometheus, loki, jaeger, kubernetes, github, all **read-only** (B5.3). One pod, one read-only
   ServiceAccount; Phase 10's executor, the only thing allowed to write, gets its own pod and ServiceAccount.
4. **Langfuse Cloud, free plan.** Harith creates the account; `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` /
   `LANGFUSE_HOST` as secrets. Each incident = one Langfuse trace (every node, every LLM call with its prompt, tokens
   and answer). Only lab data goes there (synthetic shop traffic), never a secret. Without the keys the agent runs and
   simply doesn't trace.
5. **Guardrails** (B5.2, §9): at most 25 graph steps per incident, a token budget per incident and a daily one,
   `LLM_KILL_SWITCH=true` stops every model call, tools time out after 10 s and their answers are cut to 4 KB, an
   identical prompt is answered from a cache instead of the model.
6. **Recorded incidents for tests.** In CI the agent can record every tool answer and every model answer of an
   investigation (a "cassette"). Replayed, the same investigation runs on the laptop and in unit tests without a
   cluster and without spending the LLM budget; a prompt change that asks something new fails loudly ("not
   recorded") instead of calling the model.
7. **State and its home:** LangGraph's Postgres checkpointer in a new database `agent` of the existing CloudNativePG
   cluster (its own user, as the services have); B5.1's Pydantic state. Steps go out as `AgentStepCompleted` on
   `opspilot.timeline` (B2.2) — the dashboard reads them in Phase 12, and the graded run reads them back now.
8. **How it is graded** is fixed in its own step before the first graded run, as ADR 0023 did for the detector: at
   least the root service and category against the scenario's `ground_truth`, and every claim of the root cause
   citing an evidence item.

**The steps:**
- 9.1 The agent service: FastAPI, the Kafka consumer (confluent-kafka, as the detector), B5.1's state, triage
  (severity, de-duplication within 5 min), the Postgres checkpointer, a Helm chart in `opspilot-agent`; no LLM yet.
- 9.2 The five MCP servers (read-only; timeouts, 4 KB answers), each tested against recorded answers.
- 9.3 Dependency analysis (Jaeger → NetworkX, BFS, upstream walk) and the five specialists' fixed queries → `Evidence`.
- 9.4 The LLM part: `google-genai`, hypothesis generation, the verifier, the targeted probe; guardrails and cache.
- 9.5 Langfuse Cloud tracing; cassettes (record in CI, replay in tests).
- 9.6 In the graded chaos run: the agent investigates every scenario; grading rules first; ≥ 8/12; Phase 9 wrap-up.

## What Harith does
- A Gemini API key from Google AI Studio (free, no card) → GitHub secret `GEMINI_API_KEY`; note which free model has
  the most requests a day for the project (AI Studio's rate-limit view) → `GEMINI_MODEL`. Needed from 9.4.
- A Langfuse Cloud account (free Hobby plan) → its keys as GitHub secrets. Needed from 9.5.

## Consequences
- The agent stays inside the free tier: one graded run ≈ 60 model calls instead of ≈ 400, and tests cost none.
- Less "agentic" than B5.2's five ReAct loops: the LLM doesn't choose the first queries, code does. What it gains:
  every investigation asks the same first questions, so a wrong root cause is traceable to evidence or reasoning,
  and the evidence-grounding rate (B7) is high by construction. The targeted probe keeps a bounded agentic step.
- Prompts and evidence leave CI for Langfuse Cloud (lab data only).
- Not learned here: self-hosting Langfuse (ClickHouse, S3). Say so if asked.

## Addendum 1 (2026-12-14): the tool servers (9.2)
How decision 3 was built ([`agent/mcp_servers/`](../../agent/mcp_servers/README.md)):
- **MCP SDK 2.3** (`mcp>=2.3,<2.4`, released 2026-10-02): its server class is `MCPServer`, its client one `Client` that
  takes a child process (stdio), a URL, or a server object in-process (the tests).
- **HTTP with Python's own `urllib`, for all five servers.** The tech stack table lists the `kubernetes` Python client and
  PyGithub for the agent. Neither is used: each tool here is one or two GET requests, the detector and the chaos
  runner already speak to Prometheus this way, and one HTTP layer means one way to time out, cap, record and replay
  for all five. Two packages fewer (with their own dependencies) in the image, in line with decision 2. Harith
  confirmed this on 2026-12-15, with the libraries as the alternative. Phase 10's writes (rollback, restart, scale,
  a pull request) can take either route. That choice is made there.
- **Each answer is compact JSON of at most 4 KB, and the same data structured.** The text is what a model reads
  (9.4), the structure is what code reads (9.3). Too long → items dropped from the least useful end, counted in
  `omitted`.
- **Time limits: 8 s for a tool's HTTP requests together, 10 s for the agent's wait.** A slow Prometheus then reports
  "did not answer within 8 s" instead of the call just vanishing.
- **Kubernetes access: get / list on pods, pods/log, events, Deployments and ReplicaSets, in `opspilot-apps` only**
  (`K8S_NAMESPACES`, one Role per namespace). The shop and its Redis live there. Postgres and Kafka (`opspilot-data`)
  are seen through their metrics. No Secrets, no ConfigMaps, no exec. `rollout_history` compares each revision's pod
  template with the one before, because the chaos faults are exactly such changes (an env var, an image).
- **Network:** the agent may reach Prometheus, Loki and Jaeger by pod label, and TCP 443/6443 at any address: the
  Kubernetes API and GitHub (Gemini and Langfuse need the same later). opspilot-obs has no rules of its own.
- **Jaeger: traces through API v3, the dependency links through the web UI's JSON API.** Planned was the web UI's
  API for all three tools (`/api/traces`, `/api/dependencies`). The first CI run showed Jaeger 2.23 had removed that
  API's trace search: `/api/traces?service=…` answered "404 page not found", and the tool read a 404 as "no traces"
  and passed without finding anything. So `find_error_traces` and `get_trace` use `/api/v3/traces` (OTLP JSON, the
  API obs-check.sh reads; `query.attributes={"error":"true"}` matches a span whose status is ERROR), and only
  `/api/dependencies`, which v3 lacks, stays on the old API. "No traces" is now only Jaeger's own JSON answer
  (`{"error": {"httpCode": 404, "message": "No traces found"}}`); any other 404 is an error the agent sees.
- **`open_pull_request` waits for Phase 10:** it writes. 9.2 is read-only.
- **GitHub with a token in CI.** The repository is public, so the github server works without one, but then GitHub
  allows 60 requests an hour per IP address, and CI runners share theirs with other people's jobs: the third CI run
  got "API rate limit exceeded". The k8s workflow gives `agent-up.sh` its own `GITHUB_TOKEN` (read-only, valid for
  the job only), stored as the Secret `agent-github` (`tools.github.tokenSecret`).
- **The recorded answers come from the CI cluster:** `mcp-check.sh` plants a failing trace and an error log, proves the
  read-only rights with `kubectl auth can-i`, runs every tool over MCP in the agent's pod, and uploads what the
  real systems answered. E-mail addresses are replaced as they are recorded, because recordings end up in Git: each
  address an answer gives in a field named `email` (GitHub's commits carry their authors'), wherever in that answer
  it appears. It took two CI runs to get right. Run 1 used an address-shaped pattern, which also matched
  `n+@pytest.fixture` inside a diff (the `n` of a `\n`), cut the escape in half and left a broken recording. Run 2
  replaced only the `email` fields, and the address stayed in `commit.verification.payload`, the signed commit text
  GitHub returns ("author Name <address> …"). The test now checks both places.

## Addendum 2 (2026-12-15): the investigation without an LLM (9.3)
How decision 1's "code gathers the evidence" was built ([`agent/app/investigation.py`](../../agent/app/investigation.py),
[`dependencies.py`](../../agent/app/dependencies.py), [`tools.py`](../../agent/app/tools.py)):
- **The graph:** `triage → dependency_analysis → metrics · logs · traces · k8s · changes (in parallel) → gather`.
  The five specialists write at the same moment, so `evidence` and `step_count` add up (reducers) instead of being
  replaced. An incident is investigated on its first alert, and again only when a later alert brings a service no
  round has looked at (`investigated`).
- **`Evidence.detail`, added to B5.1 (Harith, 2026-12-15, option A):** the tool's compact answer (≤ 4 KB) beside the
  one-line `summary`. 9.4's LLM reasons over it and its verifier checks claims against it; the summary is for people.
  Two bookkeeping fields join the state: `root_candidates` (9.4 starts from them) and `investigated`.
- **The shop's dependency graph has cycles.** Jaeger links a Kafka producer to its consumer, and the saga's events go
  both ways (order ↔ inventory, order ↔ payment). B5.2's "topological order" doesn't exist on a graph with cycles, so
  the walk runs on its **condensation** (each group of services that reach each other becomes one node). Inside such
  a group the order is unknown: each failing member of the deepest failing group is a candidate, the worst first.
- **"Failing"** = named in the detector's top signals (its ratio to normal), or beyond B3's SLOs (5xx share > 1 %,
  p95 > 300 ms, as many times over as it is; the SLO alert rules' PromQL), whichever is worse. The 5xx share adds
  `or 0 * <requests>`, so a service without any 5xx shows 0 % rather than nothing (see the end of this addendum).
- **Redis is not in the graph** (it emits no traces): C09's evidence comes from the k8s specialist, which lists every
  pod of `opspilot-apps`. The graph stays Jaeger's, as B5.2 says.
- **Fixed queries:** for the root candidates first, then the alerting services, at most 3 ("targets"): their errors
  (Loki), failing traces (Jaeger), rollout history (the chaos faults are Deployment changes); every pod and the
  events; the log before a target's last restart; the commits; and 12 of the detector's features for all services
  at once (`sum by (job)`), so healthy services show beside the sick one. ~30 tool calls a round.
- **Asked at the alert's moment:** metrics, logs and traces at the end of the newest alert's window, not "now". An
  evidence id is derived from the question and that moment, so a replay of the round gets the same ids, and an id
  already in the incident is not added again (two alerts from one detector poll share their window end). A failed call
  is evidence too ("no answer: …"): a missing source is visible, not silent.
- **Tool sessions:** a session per alert; a server starts on its first call (an alert that only joins starts none),
  all stop when the alert is done. The nodes are plain functions that LangGraph runs in threads; the MCP clients
  live on one event loop in a background thread, each in a task of its own from start to stop (anyio closes a
  connection only in the task that opened it). The session reaches the nodes as LangGraph's runtime context, never
  saved in a checkpoint.
- **Memory:** the five servers measured ~50 MiB each (~250 MiB together, while a round runs): the agent's request
  192 → 384 Mi, its limit 512 → 768 Mi.
- **Proof:** agent-check.sh now waits for each round; `investigation-check.sh`, late in the k8s workflow (after the
  load test and the pod kills), sends one C05-shaped alert and requires every source to answer, Jaeger's real graph
  with the saga's circle, and order-service as the root candidate. Its tool answers, the alert and the incident are
  the replay test's data: the same alert, the same graph, the servers in-process on those answers, the same result.
- **What CI run 1 showed:** the right root, the circle, every tool answering. But three summaries turned "nothing"
  into something else, and that is what the 9.4 LLM will read. "share of 5xx: no data" meant *no service answered
  5xx*, so every service with traffic now gets a value. Finished helm test pods (phase Succeeded, 0/1 ready by design)
  were counted as "not well", so they are now left out and counted. And the exporter's Kafka lag -1 ("no committed
  offset yet") was summed as a number, so the query now keeps only `>= 0`. The check asserts the first two on the
  cluster. The recording comes from the run after the fix, since a recording must match the queries that replay it.

## Addendum 3 (2026-12-15): the LLM's part (9.4)
How decisions 1, 2 and 5 were built ([`agent/app/llm.py`](../../agent/app/llm.py),
[`reasoning.py`](../../agent/app/reasoning.py)). **Harith's choices, 2026-12-15:** Gemini, not OpenAI (OpenAI has no
dependable free API tier); `gemini-3.5-flash-lite` (the most free requests a day, ~500 by third-party reports, against
~20 for Flash); the k8s workflow may call the real model on every run; up to 3 real calls from the laptop while
building. The key is the repository secret `GEMINI_API_KEY`; in the cluster a Secret (`agent-gemini`, key `key`).
- **The graph:** `gather → hypotheses → verifier → (probe → verifier, at most 3) → conclude`. Without a key the
  graph ends at gather, as in 9.3.
- **The model:** `google-genai` 3.9 (no LangChain), temperature 0 with a fixed seed, thinking level LOW (thinking
  tokens count), 3 attempts on 429 / 5xx, 60 s each. Answers are JSON in a given schema, or one function call (the
  probe), which our code runs; the SDK's automatic function calling is off.
- **Grounding by construction, then checked:** in the answer's schema `root_service` is an enum of the services the
  evidence names (Jaeger's graph, the pods, the alerts), `category` an enum of the chaos scenarios' 11 ground-truth
  categories with general meanings (the model sees the label set 9.6 grades, never an answer), cited ids an enum of
  the evidence ids. Code checks again: ids that don't exist are removed, a hypothesis without support is dropped, and
  only a "supported" verdict with confidence ≥ 0.7 makes a root cause.
- **The verifier is told it didn't write the hypotheses**, that the alert says something was unusual but not why, that
  a fault which healed by itself is "transient", and that startup warnings are normal. These are general rules,
  written after the smoke test below. "Unsure" is capped below 0.7 in code.
- **The probe** offers every tool the five servers declare (MCP's `list_tools`, 15 tools) as function declarations,
  with the alert's moment to pass as `at` / `end`. Its answer becomes evidence ("probe N: …"). At most 3 per incident,
  not per round.
- **Conclusions:** `status` gains `diagnosed` (a root cause the review supports) and `escalated` (none: the reason
  and the best guess on the timeline, for a human). An LLM that can't be asked (kill switch, budget, an error)
  escalates; the agent never guesses without it. Two state fields join B5.1: `probes`, `next_check`.
- **Guardrails** (decision 5): an identical question (model, instructions, prompt, schema) is answered from the
  cache (Postgres `agent_llm_cache`, no expiry: same question, same answer); `LLM_KILL_SWITCH=true` refuses every
  model call (the cache still answers, as it calls nothing); 200 000 tokens per incident (`token_usage`) and
  3 000 000 a day, UTC (`agent_llm_usage`, so it holds across pods and restarts); 25 graph steps (the routes leave
  room for conclude). Counters on `/metrics` (`agent_llm_*`) and `/status`.
- **Kafka:** a round with the model takes minutes inside the consumer loop, so `max.poll.interval.ms` goes from
  5 to 30 minutes (above the worst case the timeouts allow).
- **CI:** `agent-check.sh` runs with the kill switch on, and checks that its rounds end escalated and the model was
  never asked. `investigation-check.sh` switches it off for its one alert (a helm upgrade, a new pod) and checks
  hypotheses, cited ids, the review and the conclusion. A busy Gemini (429 / 500 / 503 / no answer) is a warning,
  because Google's capacity is not ours to prove; a request it rejects (400) fails the run.
- **The smoke test (3 real calls, ~35 000 tokens)** on CI's recorded 9.3 incident:
  - The schemas with their enums and the 15 real tool declarations (`anyOf` with null included) were accepted.
  - One 503 ("high demand") was retried by the SDK.
  - A hypothesis call was ~13 000 tokens for a 31 000-character prompt.
  - The probe picked a sensible query and passed the alert's moment.
  - The judgement was weak. The scene was pods killed and replaced, a planted alert, everything healthy again. The
    model said "order-service, dependency_down, 0.85", and the reviewer agreed word for word, noting the 0 % 5xx
    without lowering anything. That is why the reviewer's instructions above were written. 9.6 grades it on the
    12 scenarios.
- **Recordings:** the 9.3 replay data stays the one recorded without the model. A recording made with it on also holds
  the probes' answers, so it can't be replayed without the model's answers, which 9.5 records (cassettes).

## Addendum 4 (2026-12-16): tracing and cassettes (9.5)
How decisions 4 and 6 were built:
- **Langfuse's own SDK, 5.3** (`langfuse>=5.3,<5.4`, released 2026-12-02; OpenTelemetry underneath, which B3 plans for
  the Python services anyway; it brings `opentelemetry-sdk` and the OTLP HTTP exporter). The tracing is explicit, in
  our code (`app/tracing.py`), not LangChain's callback: decision 2 again.
- **One trace per incident**, its id `Langfuse.create_trace_id(seed=<incident id>)`: anyone with the incident id finds
  it, and a later alert of the incident joins the same trace. Each alert's run is a root (`agent`), each graph node a
  span inside it (output: its timeline line), each tool call a `tool` observation inside the node that made it (also
  from the specialists' parallel threads: LangGraph copies the context into them), each model question a
  `generation` (prompt, answer, tokens, "cached"). A guardrail's refusal is a WARNING (a new `LlmRefused`, still an
  `LlmUnavailable`), a failed call an ERROR, LangGraph's interrupt (Phase 10) not an error.
- **Without the keys nothing is traced**; with them, the SDK sends in the background, so an unreachable Langfuse never
  holds an investigation up. The settings are the SDK's own names: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`,
  `LANGFUSE_BASE_URL` (the region; decision 4 said `LANGFUSE_HOST`, which SDK 5 still reads but no longer prefers),
  `LANGFUSE_TRACING_ENVIRONMENT` (CI: `ci`), `LANGFUSE_RELEASE` (the image tag). In the cluster the keys come from the
  Secret `agent-langfuse`; in CI from the repository secrets of the same names.
- **What leaves for Langfuse Cloud** is decision 4's lab data: prompts built from the shop's synthetic metrics, logs and
  traces. The tools answer with GitHub logins, never e-mail addresses, and with no credentials.
- **CI reads the trace back** (`python -m app.tracing <incident>`, Langfuse's public API `GET /api/public/v2/observations`;
  SDK 5 has no "get a trace" any more): one root, a span per timeline entry, a generation per question. Wrong keys or
  a trace that hasn't arrived within 3 minutes fail the run; Langfuse unreachable is a warning, as a busy Gemini is.
- **The cassette** (decision 6): the tools' half already existed (9.2's `Recorder`, the HTTP answers, headers never).
  The model's half: every answer (from the model or the cache) is a line of `gemini.jsonl` in the same folder, with
  the question's key, purpose and prompt. `ReplayModel` answers by that key; a question not recorded raises
  `NotRecorded` (not an `LlmUnavailable`: a replay must fail, not escalate) and shows the prompt's lines that changed,
  or says that the instructions, schema or tools did.
- **Two changes so that replay is exact.** (1) The prompt showed Kubernetes and GitHub evidence with the moment the
  agent asked (the agent's clock), so no replay could produce the same prompt; it now says "now (after the alert)",
  and the state keeps the moment. (2) The replayed tool servers' clock is the time of the next recorded request
  (`Replay.now()`), and a request made again gets the answer recorded the second time, so a probe minutes after the
  gather sees what CI saw (Kubernetes' events print their window).
- **Cassettes live in `agent/tests/data/cassettes/<name>/`** with a `source.json` naming the run. The first,
  `pod-kills-healed` (run 49777513719), replays offline to exactly the incident CI reached. 9.3's
  `investigation-recorded` stays the test of the path without the model.
