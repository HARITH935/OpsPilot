# agent/tests

pytest, no network: in-memory store and checkpointer, a fake Kafka, the app over real HTTP on a free port. `data/`
holds the 50 `AnomalyDetected` events of 8.5's graded run (chaos run 49250332712), so the parsing and the incident
grouping are tested on what the detector really publishes. Tests marked `postgres` run against a real database when
`AGENT_TEST_POSTGRES=1` and the `PG*` variables are set (CI's `python-agent` job); here they are skipped.
