# agent/tests

pytest, no network: in-memory store and checkpointer, a fake Kafka, the app over real HTTP on a free port. `data/`
holds the 50 `AnomalyDetected` events of 8.5's graded run (chaos run 49250332712), so the parsing and the incident
grouping are tested on what the detector really publishes. Tests marked `postgres` run against a real database when
`AGENT_TEST_POSTGRES=1` and the `PG*` variables are set (CI's `python-agent` job); here they are skipped.

The tool servers (9.2): `test_mcp_common.py` (HTTP against a real local server: time limits, errors, the 4 KB rule,
recording and replay) and `test_mcp_servers.py`, each server's tools through a real MCP client on **hand-made** answers
in each API's format, for cases a healthy cluster rarely shows (NaN, an OOM kill, a crash loop, 30 series), plus one
server started as a child process and spoken to over stdio.

`test_mcp_recorded.py` runs `check.py`'s own steps on what the **real** systems answered: `data/mcp-recorded/` holds
one run of `deploy/k3s/mcp-check.sh` on the CI cluster (artifact `mcp-recorded`; `source.json` names the run and the
trace it planted). Every check must pass on it, every recorded answer must be asked for, and no recording may hold a
credential or an e-mail address. To refresh: download a newer `mcp-recorded`, replace the five `.jsonl` files and
`source.json`, run the tests.

The investigation (9.3): `test_dependencies.py` (the graph on the shop's real Jaeger links: the saga's circle, the
root behind the gateway, a service Jaeger never saw), `test_tools.py` (the agent's tool sessions: in-process servers
on the recordings, threads, a server that can't start, a tool that hangs, a real child process),
`test_investigation.py` (the whole graph on hand-made answers in C05's shape: every source, the root candidate, a
second round only for a new service, no second copy of the evidence for the same moment, a failed tool kept as
evidence) and `test_investigation_recorded.py`: the alert
`investigation-check.sh` sent on the CI cluster, replayed on what the real systems answered then
(`data/investigation-recorded/`, artifact `investigation-recorded`); it must reach the incident CI reached. That
recording is from a run without the LLM: a newer artifact made with the LLM on also holds the probes' answers, so
until 9.5 records the model's answers too, refresh it only from a run without the key.

The LLM's part (9.4): `test_llm.py` (the real google-genai SDK against a local fake Gemini: the request on the wire,
the key in a header and never in the URL, a structured answer, a function call, 429 / not JSON / blocked as reasons;
the guardrails: the cache, the kill switch, the incident's and the day's budgets; the ledger in memory and Postgres)
and `test_reasoning.py` (the whole graph with a scripted model: a supported hypothesis becomes the root cause with
real citations; invented ids, unknown services and categories dropped; "unsure" never confident, so a probe runs a
tool the model picked; three probes without certainty → escalated; the kill switch and a failed review escalate; the
routes keep to 25 steps; answers in odd shapes survived, not crashed on; a probe that repeats a query stays
bounded). No test calls the real Gemini.
