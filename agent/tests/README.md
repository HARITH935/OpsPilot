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
