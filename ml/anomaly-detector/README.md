# Anomaly Detector

Phase 8 ([ADR 0021](../../docs/adr/0021-phase8-foundations.md)): an LSTM autoencoder learns what *normal* telemetry
looks like on the CI cluster, and raises an alarm when the present doesn't fit. Built step by step; what exists so far:

| Part | What it does | Step |
|---|---|---|
| `features.yaml` | the exact PromQL behind every number the detector reads: 60 features, 13–17 per service | 8.1b |
| `export.py` | asks Prometheus for every feature over a time range and writes a CSV.gz, a row every 15 s | 8.1b |
| the model, thresholds, serving | not built yet | 8.2–8.4 |

## The features (`features.yaml`)
One file, read twice: by the export (training data) and later by the detector itself (serving), so both compute
exactly the same numbers. Each query gives **one series for the whole service**, summed over its pods, so a pod the
autoscaler adds creates no new series. Rates are over 1 minute.

| Service | Features |
|---|---|
| api-gateway (14) | requests/s, 5xx share, 4xx share (without 429), p95, p99, heap, GC, CPU, memory, restarts, pods ready, 429s/s, Redis errors/s, open breakers |
| order-service (17) | requests/s, 5xx share, p95, p99, order-list p95, heap, GC, CPU, memory, restarts, pods ready, DB connections, DB wait, consumer lag, outbox backlog, cancelled orders/min, saga p95 |
| inventory-service (16) | requests/s, 5xx share, p95, p99, heap, GC, CPU, memory, restarts, pods ready, DB connections, DB wait, consumer lag, outbox backlog, cache hit share, cache errors/s |
| payment-service (13) | heap, GC, CPU, memory, restarts, pods ready, DB connections, DB wait, consumer lag, outbox backlog, provider calls/s, provider failures/s, open breakers (no HTTP features: its work arrives through Kafka) |

An empty cell in the export means "no data at that moment" (no request in the last minute → no latency). A feature
with **no data at all** in the whole range means a wrong query or something not scraped: the export fails (exit 1)
so it's found before a 24 h collection, not after.

## Run it
```bash
uv sync
uv run python export.py --list                     # every feature and its query; touches nothing
uv run python export.py --prometheus http://localhost:9090 \
  --start 2026-12-10T10:00:00Z --end 2026-12-10T15:00:00Z --out data/normal/day1-slice0.csv.gz
```
In CI Prometheus is reached through a port-forward to the cluster (the `normal-traffic` workflow, step 8.1b).

## Develop
```bash
uv run pytest -q && uv run ruff check . && uv run ruff format --check .
```
The tests use a stand-in Prometheus (a fake, and a small local web server), so no cluster is needed.
