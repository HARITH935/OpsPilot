# Anomaly Detector

Phase 8 ([ADR 0021](../../docs/adr/0021-phase8-foundations.md)): an LSTM autoencoder learns what *normal* telemetry
looks like on the CI cluster, and raises an alarm when the present doesn't fit. Built step by step; what exists so far:

| Part | What it does | Step |
|---|---|---|
| `features.yaml` | the exact PromQL behind every number the detector reads: 60 features, 13–17 per service | 8.1b |
| `export.py` | asks Prometheus for every feature over a time range and writes a CSV.gz, a row every 15 s | 8.1b |
| [`normal-traffic`](../../.github/workflows/normal-traffic.yml) | the workflow that makes the training data: the chaos lab's cluster, a slice of the day's shopping, then the export | 8.1d |
| `opspilot_detector/model.py` | the LSTM autoencoder (B4's sizes), its training with early stopping, per-feature errors | 8.2a |
| `opspilot_detector/dataset.py` | from the exported files to one service's windows: split by time, scaling, gaps left out | 8.2b |
| training on the real data, thresholds, serving | not built yet | 8.2c–8.4 |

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
  --start 2026-12-10T10:00:00Z --end 2026-12-10T15:00:00Z --out data/normal/day1-segment1.csv.gz
```

## Collecting normal data (the `normal-traffic` workflow)
One simulated day is played by **5 CI jobs at the same time**, each on its own fresh cluster set up exactly like the
chaos lab (three kind nodes, `values-chaos.yaml`, the observability stack), each playing its slice of
[`loadgen/daily.py`](../../loadgen/README.md#the-daily-load-dailypy): from hour 0, 4.8, 9.6, 14.4 and 19.2, for 5 h
(12 min overlap). At the end each job exports every feature from its own Prometheus and keeps two files as an
artifact `normal-data-<day>-segment<n>` (90 days): the CSV.gz and a JSON note of where it came from (run, commit,
image tag, slice, start / end, Locust's exit code). Shopping starts **15 min before the slice and isn't recorded**: each
job starts on a cold cluster, and in the first proof run the jump from nothing to 60 shoppers gave ~2.5 min of 5xx and
an open breaker until the autoscaler had added pods (then 20 min without a single 5xx). A real day never jumps like
that, so it isn't normal.
```bash
gh workflow run normal-traffic -f day=day1 -f hours=5   # ~6 h, 5 of the 20 free job slots; day2 = the false-alarm day
gh run download <run id> --pattern 'normal-data-*' --dir data/normal/day1   # then commit them (8.1e)
```
On a pull request that changes the features, the export, the daily load or the lab's values, it runs one 24-min
segment at the day's peak instead (60 shoppers, order lists): proof that the busiest load runs clean and that every
feature has data on the real cluster.

## The model (`opspilot_detector/model.py`)
One per service. It reads a window of 40 steps (10 min) of that service's features, squeezes it into 16 numbers and
rebuilds the 40 steps from them: encoder LSTM 2 × 64 → 16 → decoder LSTM 2 × 64 (Part B §B4). Trained on normal
windows only; the **reconstruction error** (mean squared, per window) is the anomaly score, and the error per feature
says which signals broke. `train()` uses Adam and **early stopping**: it keeps the epoch that scored best on the
validation windows and stops once `patience` epochs brought nothing better. The same seed gives the same model.

What the tests found on made-up data (sine waves as "normal", a spike or a dead signal as "broken"):
- **It learns in steps**, plateau then drop, and a full wave within the window comes last: with ~640 updates only the
  slowest wave is learned, with ~3,800 (about what one service's real data gives) all three, 14-16× better than
  guessing each window's middle (`uv run pytest -m slow`, ~2 min). Hence a generous `patience` (10).
- **Raw per-feature errors can't be compared across features:** a feature the model rebuilds poorly even when all is
  well always looks worst. Blame must compare each feature with its own normal error level (step 8.3).
- Broken windows score above all 200 unseen normal ones, for every feature and both kinds of break.

PyTorch comes from PyTorch's CPU-only index on Linux (PyPI's Linux build brings ~2.5 GB of GPU libraries).

## From files to windows (`opspilot_detector/dataset.py`)
For one service, from all segments of a day:
1. **Its columns**, in `features.yaml`'s order (the order its model sees them in, in training and serving).
2. **Split by time, per segment:** the first 80 % for training, the last 20 % for validation. Every part of the day is
   in both halves, and no validation window overlaps a training one, so validation is data the model never saw.
3. **Min-max scaling, fitted on the training rows only:** each feature's training minimum → 0, maximum → 1.
   Validation (and later live data) may go below 0 or above 1. A feature that never moved in training (restarts,
   5xx shares: 16 of the 60 in a normal run) keeps its own unit instead of dividing by zero, so a restart shows up as
   1.0. The `Scaler` is saved as JSON next to the model: serving must scale exactly the same way.
4. **Windows of 40 steps**, one step apart, cut inside each part (never across the 80/20 cut or between segments).
   A window with a missing value is left out, and counted.

A 5 h segment (~1,200 rows) gives ~920 training and ~200 validation windows; a day of 5 segments ~4,600 + ~1,000
per service.

## Develop
```bash
uv run pytest -q && uv run ruff check . && uv run ruff format --check .
uv run pytest -q -m slow   # the model with a real amount of training (~2 min)
```
The tests use a stand-in Prometheus (a fake, and a small local web server), so no cluster is needed.
