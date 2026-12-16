# agent/mcp_servers

The agent's five **tool servers** (Part B §B5.3, step 9.2, [ADR 0024](../../docs/adr/0024-phase9-foundations.md)):
small programs that each answer questions about one system, spoken to over **MCP**, the Model Context Protocol. MCP
is a standard way for an AI application to ask a tool server "what tools do you have?" and "run this tool with these
arguments". The agent starts each server as a child process in its own pod and speaks MCP with it over stdin/stdout.
All five are **read-only**.

| Server | Tools | Asks |
|---|---|---|
| `prometheus.py` | `query_promql(query, at?)`, `query_range(query, minutes, step_seconds, end?)`, `list_alerts()` | Prometheus' HTTP API |
| `loki.py` | `query_logql(query, minutes, limit, end?)`, `top_errors(service, minutes, limit, end?)` | Loki's HTTP API |
| `jaeger.py` | `find_error_traces(service, minutes, limit, end?)`, `get_trace(trace_id)`, `service_dependencies(minutes, end?)` | traces from API v3 (`/api/v3/traces`, OTLP JSON); the links from the web UI's `/api/dependencies` |
| `kubernetes.py` | `get_pods(namespace, app?)`, `get_events(namespace, minutes, name?)`, `get_logs(pod, namespace, tail, previous, container?)`, `rollout_history(deployment, namespace)` | the Kubernetes API, with the pod's own ServiceAccount |
| `github.py` | `recent_commits(hours, path?, ref, limit)`, `get_diff(sha)`, `get_file(path, ref, start_line, lines)` | GitHub's REST API (the public repository) |

B5.3's `open_pull_request` writes, so it comes with the code fixes in Phase 10, in the executor's pod. B5.3's sixth
server, `memory` (`similar_incidents`, `get_runbook`), comes with incident memory in Phase 11.

| Shared file | What it does |
|---|---|
| `common.py` | HTTP on Python's own `urllib`, as the detector and the chaos runner do: GET only; a time limit; at most 4 MB read; an error status becomes a message that says why. The 4 KB rule. Recording and replaying answers. What hides the lab's switches (9.6) |
| `promdata.py` | Prometheus' result shapes → short series (Loki's metric queries answer in the same shapes) |
| `launch.py` | how the agent starts a server: the command, and the environment variables that server may see |
| `check.py` | every tool called over MCP against the real systems: `deploy/k3s/mcp-check.sh` runs it in the agent's pod (k8s workflow) |

## The rules every tool keeps
- **At most 4 KB of text per answer** (B5.2). The answer is compact JSON. If it is too long, items are dropped from the
  least useful end until it fits, and `omitted` says how many were dropped. Each tool lists the most useful first: the
  biggest value, the failing span, the warning event. Logs are the exception: there the oldest lines go first. The
  same data also comes back structured, for the code in 9.3.
- **10 seconds.** The agent stops waiting for a tool after 10 s. Each tool gives its HTTP requests 8 s together, so
  its own "did not answer within 8 s" arrives before that.
- **Errors say why.** Prometheus' "parse error at char 5", Kubernetes' "pod not found", GitHub's "rate limit". A model
  that wrote a bad query (the targeted probe, 9.4) can read the message and correct the query.
- **Arguments are checked before use.** Names go into URLs and queries (LogQL, label selectors), so they must look
  like Kubernetes names (`a-z`, `0-9`, `-`, `.`). A quote, a brace or `..` can't change the query.
- **Each server sees only its own settings** (`launch.py`): only the github server gets `GITHUB_TOKEN`, and none of
  them gets the agent's database password.
- **The lab's switches are hidden** (step 9.6, [ADR 0026](../../docs/adr/0026-grading-the-agent.md)). The chaos lab
  names its faults (`CHAOS_*` settings, "CHAOS: …" log lines, `InjectedFaultException`): the answer key, not a
  symptom. Anything matching `chaos|injected.?fault` is hidden before an answer leaves a server: a line in which the
  lab speaks (a changed `CHAOS_*` setting, a log line, an event about a Chaos Mesh object) is left out; a lab name in
  a real symptom (an error log's exception, a failed span, a metric label) becomes `[hidden]`. The symptoms, the new
  revision and real settings (`DB_URL`, the pool size, `PAYMENT_FAILURE_RATE`) stay. `tests/test_lab_hidden.py`.
- **Read-only, twice over.** The servers only send GET. In Kubernetes the ServiceAccount may only `get`/`list` pods,
  their logs, events, Deployments and ReplicaSets, and only in `opspilot-apps`
  ([rbac.yaml](../../deploy/helm/agent/templates/rbac.yaml)). `mcp-check.sh` proves it with `kubectl auth can-i`:
  no delete, patch or exec, no Secrets, no other namespace.

## Tested against recorded answers
`common.Recorder` appends every HTTP exchange (request, status, body; **never the headers**, which carry the tokens)
to a JSON-lines file when `MCP_RECORD_FILE` is set. Each address an answer gives in a field named `email` is replaced
wherever in that answer it appears, the signed commit text included. `mcp-check.sh` records one full run of
`check.py` against the CI cluster and uploads the files (artifact `mcp-recorded`). `tests/test_mcp_recorded.py`
replays them (`common.Replay`, data in `tests/data/mcp-recorded/`): check.py's own steps, no network. A request that
was never recorded fails loudly, and so does a recorded answer no step asks for. Times that depend on "now" (a
window's start and end) are left out when matching.

## Commands
```bash
uv run pytest -q tests/test_mcp_common.py tests/test_mcp_servers.py tests/test_mcp_recorded.py   # here, no cluster
PROMETHEUS_URL=http://localhost:9090 uv run python -m mcp_servers.prometheus   # one server on stdio (an MCP client starts it)
deploy/k3s/mcp-check.sh                                                # in CI: every tool, real systems, recordings
```
