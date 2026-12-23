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
| `train.py` + `opspilot_detector/training.py` | one model per service on one or more days of normal data; every run recorded by MLflow (local SQLite) | 8.2c, 8.3c |
| [`data/normal/`](data/normal/) | the committed normal days, exactly as exported, and what was seen in them | 8.1e |
| `opspilot_detector/detector.py` | the alarm: the score (the error of a window's newest minute), threshold, 3 breaches in a row, the top-3 signals relative to normal | 8.3a, 8.3b |
| `evaluate.py` + `opspilot_detector/evaluation.py` | the false-alarm rate on a whole normal day, scored step by step the way serving will | 8.3b |
| `release.py` + `opspilot_detector/release.py` | a model version as one reproducible file for a GitHub Release, checked against `features.yaml` and the data | 8.3d |
| `serve.py` + `opspilot_detector/serving.py` | serving: polls Prometheus every 15 s, scores like `evaluate.py`, publishes `AnomalyDetected` to Kafka; `/metrics`, `/status`, health | 8.4 |
| `Dockerfile`, [chart](../../deploy/helm/anomaly-detector/) | the image (Ubuntu, Python from uv, `model-v1` checksum-pinned) and its Helm chart in `opspilot-agent` | 8.4 |
| `grade.py` + `opspilot_detector/grading.py` | the model against the three SLO rules on the chaos scenarios: detected, time to detect, right service, false alarms before | 8.5 |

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

**Judged against their own recent past (step 8.7, [ADR 0021](../../docs/adr/0021-phase8-foundations.md) addendum 9).**
The latency-like features are not read on a fixed scale:
- **The features:** `latency_p95_s`, `latency_p99_s`, `order_list_p95_s`, `saga_p95_s` and `db_wait_s`.
- **The formula:** each becomes `log((x + k) / (base + k))`. `base` is the median of its positive values in the 30
  minutes before, and `k` is 5 ms, 0.5 s or 1 ms (`relative:` in the file).
- **Why:** a slow CI machine's busy afternoon then reads ~0, while C03's jump from 1.6 to 21 ms in a minute stands out,
  although 21 ms is less than a slow afternoon.
- **Where it happens:** in one function, `dataset.judged_against_recent`, which training, `evaluate.py` and serving
  share. A segment's first 30 minutes are only history, and serving fetches them in addition.
- **The file goes with the models.** `train.py` saves the `features.yaml` it trained with next to the models, and
  `evaluate.py` and `release.py` use that copy. So a model is never scored on numbers made by a newer rule.
  `model-v1`'s file has no `relative:` section, so it runs exactly as before.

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
gh workflow run normal-traffic -f day=day1 -f hours=5   # ~6 h, 5 of the 20 free job slots; one day per run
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
1. **Its columns**, in `features.yaml`'s order (the order its model sees them in, in training and serving). An empty
   cell of a feature listed under `zero_when_empty` becomes 0: it's empty because nothing happened in that minute (no
   request → no latency). day1's order-list p95 is empty for up to 3.6 h at night; without this, order-service would
   lose 40 % of its windows, nearly its whole night. Serving reads empty cells the same way (`read_empty_as_zero`).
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

## Training (`train.py`)
```bash
uv run python train.py --data data/normal/day1 --out out/day1           # the 4 services (minutes, CPU only)
uv run python train.py --data data/normal/day1 --data data/normal/day2 --data data/normal/day3 \
  --out out/day1-day2-day3                                              # several days: --data once per day (8.3c)
uv run mlflow ui --backend-store-uri sqlite:///out/day1/mlflow.db       # the runs in a browser: http://127.0.0.1:5000
```
With several days, every segment of every day goes in, each split 80/20 by time on its own, and the dataset hash
covers all their files. A day given twice is refused.
Per service `out/day1/<service>/` gets `model.pt` (the weights), `scaler.json` and `training.json` (sizes, the loss of
every epoch, the best epoch, the time). MLflow records the same in `out/day1/mlflow.db`, with the dataset's SHA-256
as a tag, so a model always says which data made it. No server (ADR 0021 addendum 2: MLflow 3.18 refuses its old
plain-files store, so the full `mlflow` with a local SQLite file; it's in the uv group `train`, which the
`normal-traffic` export leaves out). `out/` is not committed: a model version becomes a GitHub Release (8.3).

### On day1 (2026-12-11, the laptop's CPU, 8.2 min for all four)
| Service | Features | Windows (train / val) | Best epoch / ran | Validation loss | vs guessing the average | Time |
|---|---|---|---|---|---|---|
| api-gateway | 14 | 4,611 / 1,005 | 17 / 27 | 0.00354 | 10.7× better | 87 s |
| order-service | 17 | 4,611 / 1,005 | 19 / 29 | 0.00365 | 4.7× better | 96 s |
| inventory-service | 16 | 4,611 / 1,005 | 26 / 36 | 0.00252 | 3.7× better | 111 s |
| payment-service | 13 | 4,611 / 1,005 | 54 / 64 | 0.00713 | 1.9× better | 191 s |

"Guessing the average" = always answering each feature's training mean; the model must beat it to have learned
anything. Training and validation loss are about equal for every service, so the models didn't learn the training
windows by heart. The hardest features are sawtooth-shaped: the JVM heap (filled, then emptied by the garbage
collector) and the outbox backlog (filled, then emptied by the publisher); 8.3's attribution compares each feature
with its own normal error, so they don't get blamed just for being hard.

**Patience checked on real data:** payment-service's validation loss sat at ~0.0075 from epoch 5 to 50 and then fell
(the plateau seen on made-up data, 8.2a). With patience 30 instead of 10 it went on to epoch 82, but only 0.4 % lower
(0.00710) for 2.7× the time; api-gateway found the same best epoch (17). Patience stays 10.

## The alarm (`opspilot_detector/detector.py`)
Training also writes `detector.json` per service, from the validation windows the model never trained on:
- **The score:** a window's reconstruction error over its **newest 4 steps** (the last minute), averaged over the
  features. The model still reads and rebuilds all 40 steps; only the last minute's error counts. Averaged over all
  40 steps (8.3a), one 15-second spike stayed in the score of 40 windows in a row, 10 minutes of alarm from one blip
  (see the false-alarm rate below; ADR 0021 addendum 3). `detector.json` records `newest_steps`; one without it is
  refused, so an old whole-window threshold can't be read against newest-minute scores.
- **The threshold:** the 99.5th percentile of their scores (B4), so on normal data a score is above it 0.5 % of the time.
- **Three breaches in a row:** a single window over the line is often a blip; the alarm needs 3 scores in a row
  above it, 15 s apart. A window with a gap has no score and breaks the run.
- **The top 3 signals:** each feature's error divided by its own normal error (its mean on the validation windows).
  A raw comparison would always blame the sawtooth features, which are hard to rebuild even when all is well.

| Service | Threshold | Validation windows above it | With 3 in a row |
|---|---|---|---|
| api-gateway | 0.01378 | 6 of 1,005 | 1 window, 1 alarm |
| order-service | 0.01691 | 6 of 1,005 | 1 window, 1 alarm |
| inventory-service | 0.01871 | 6 of 1,005 | 2 windows, 2 alarms |
| payment-service | 0.03530 | 6 of 1,005 | 2 windows, 1 alarm |

Day1's models, retrained for the new score: the weights came out byte for byte the same (same seed), only the lines
moved. They're higher than 8.3a's whole-window lines (0.0105 / 0.0101 / 0.0056 / 0.0131) because a window's newest
steps are the hardest to rebuild. Scoring later must use the **saved** scaler: scaled afresh, the same validation
windows were 62–100 % above the line.

## The false-alarm rate (`evaluate.py`)
```bash
uv run python evaluate.py --data data/normal/day2 --models out/day1 [--out report.json]
```
It plays a whole normal day through the detector the way serving will: for each service and segment, one window per
15 s step in time order, scaled with the saved scaler, scored, then the 3-in-a-row rule (afresh in each segment:
segments are separate clusters). On a normal day every alarm is a false one, so the **false-alarm rate** is the share
of scored steps with the alarm on. "Any service" counts a step once if any service alarms: what an on-call engineer
would feel. The target (Phase 8) is < 5 %. It also prints each service's worst window and the signals it blames.

**Day2, which no model trained on**, against day1's models, both ways of scoring (same models, same day):

| Service | Score = all 40 steps (8.3a) | Score = the newest 4 steps (8.3b) |
|---|---|---|
| api-gateway | 22.36 % (longest 142 min) | 13.13 % (longest 44 min) |
| inventory-service | 11.14 % | 2.48 % |
| order-service | 10.05 % | 4.87 % |
| payment-service | 7.02 % | 0.19 % |
| **any service** | **32.44 %** | **14.48 %: target missed** |

(On day1 itself, the day they trained on: 6.37 % → 0.95 %.) The newest-minute score more than halves the false
alarms on a day the models never saw, so it stays. What's left has one cause, found by splitting the alarms by
segment and by signal:
- day2's segments 1, 2 and 5 (night, morning, evening) are clean, under 1 % for every service; payment is clean all
  day;
- the alarms sit in **segment 3** (hours 9.6–14.6) and, for the gateway, segment 4. In segment 3, under exactly
  day1's load, peak latency was ~2× day1's (gateway p95 ~61 ms against ~33 ms, order-service ~71 ms against ~33 ms;
  still far under the 300 ms SLO), likely a slower CI machine. In segment 4 the gateway's memory sat ~20 MB above
  anything day1 showed.

Normal, just not in day1: **one day of training doesn't contain the normal variation between machines.** Swapped
round, models trained on day2 stay calm on day1 (1.26 % any service, every service under 0.6 %): day2 contains day1's
variation, not the other way round. So 8.3c trains on day1 + day2 and measures the false-alarm rate on a third day no
model saw (ADR 0021 addendum 4). The cost to watch in 8.5: a wider normal can make a fault that only doubles latency
harder to see.

### Leave one day out (8.3c): the target is missed, and why
With three normal days, each day gets its turn as the one no model saw: train on the other two, measure on it. Fixed
before any result was seen: report the **average** of the three and the **worst** (ADR 0021 addendum 5).

| Trained on | Tested on | api-gateway | inventory | order | payment | **any service** |
|---|---|---|---|---|---|---|
| day1 + day2 | day3 | 10.86 % | 2.08 % | 2.79 % | 0.38 % | **11.69 %** |
| day1 + day3 | day2 | 0.95 % | 0.83 % | 0.48 % | 0.14 % | **2.38 %** |
| day2 + day3 | day1 | 0.07 % | 1.08 % | 0.10 % | 0.09 % | **1.34 %** |
| | | | | | **average** | **5.14 %** |
| | | | | | **worst** | **11.69 %** |

**The < 5 % target is missed**: just on the average, clearly on the worst day. What the worst day is made of:
- day3's segments 1, 2, 3 and 5 are clean (0.52–1.38 % any service). **Segment 4 alone is 54.82 %**: 637 of its
  1,162 steps, 94 % of the day's alarm steps.
- Segment 4 was the slowest of all 15 segments: for its first 3 hours the p95 latency was ~2.2× day1's under the same
  load (the gateway's peak p95 0.13 s; at most 0.09 s anywhere else), and it is the only one where order-service ran
  **3 pods** (never more than 2 in day1 or day2). The alarms blame exactly that: the gateway's p99 / p95, and
  `pods_ready`, memory and GC for the others. Normal behaviour (the autoscaler doing its job on a slow machine), just
  never seen in training.
- Its cold start (the first 30 minutes, data/normal/README.md) explains 118 of those steps; without them day3 is
  still 9.86 %. The slow peak is the cause, not the artefact.

Why it is reported, not tuned away: the second row shows what more varied training does. Day2, which day1's models
alone got 14.48 % wrong, drops to 2.38 % once day3 (with a slow peak of its own) is in training. So the cause is
known, rare slow machines in CI, and two days of 5 machines still don't contain all of them. A higher line or more
breaches in a row would hide this, and would hide faults with it. The release is trained on all three days, so it has
seen one slow peak with 3 pods (Harith, 2026-12-13: report it honestly and move on); 8.5 shows what that costs in
detection.

### The release models: all three days (2026-12-13, the laptop's CPU, 31 min for all four)
`train.py --data data/normal/day1 --data data/normal/day2 --data data/normal/day3 --out out/day1-day2-day3`: 15
segments, 18,016 rows, dataset `sha256 114dd2614517…`. Not committed (`out/`): they are `model-v1` (below).

| Service | Windows (train / val) | Best epoch / ran | Validation loss | Threshold | Time |
|---|---|---|---|---|---|
| api-gateway | 13,831 / 3,015 | 20 / 30 | 0.00169 | 0.01049 | 265 s |
| order-service | 13,831 / 3,015 | 87 / 97 | 0.00166 | 0.00807 | 826 s |
| inventory-service | 13,831 / 3,015 | 8 / 18 | 0.00207 | 0.01210 | 151 s |
| payment-service | 13,831 / 3,015 | 62 / 72 | 0.00402 | 0.03209 | 607 s |

Played through the days they trained on: 1.29 % (day1), 1.98 % (day2), 1.82 % (day3, its slow segment included), any
service. That is a sanity check, not a result: the honest numbers are the held-out ones above.

## The release (`release.py`)
A model version is one file in a GitHub Release (ADR 0021 decision 7: no registry server).

```bash
uv run python release.py --models out/day1-day2-day3 \
  --data data/normal/day1 --data data/normal/day2 --data data/normal/day3 --version model-v1 --out out/release
```
`model-v1.tar` holds the folder `model-v1/`: `manifest.json` (each service's MLflow run id, alarm line and best
epoch; the data's fingerprint and its segment files; every file's sha256), `features.yaml` (the queries the models
were trained on) and `<service>/` with training's 4 files. Unpacked it is a `train.py` output folder, so
`evaluate.py --models model-v1` takes it as it is. Next to it, `model-v1.tar.sha256` for `shasum -a 256 -c`.

Before writing anything it refuses: a service without a model (it would never alarm), a model `features.yaml` doesn't
know, a missing file, weights that don't load, columns other than `features.yaml`'s, and models trained on other data
than the folders given (each `training.json`'s fingerprint against the one recomputed from the files).

**Reproducible:** no dates, no owner, a fixed order, so the same files give the same bytes (a test copies the models
with other file dates and compares). Anyone can rebuild it from the committed data and the trained models and compare
the sha256. Not gzipped: gzip saves 9.6 % here (2,058,240 → 1,859,882 bytes; the weights are near-random floats), and
its bytes depend on the zlib build.

### model-v1 (2026-12-13)
| | |
|---|---|
| file | `model-v1.tar`, 2,058,240 bytes, 18 files |
| sha256 | `8a78d188b64e9f31628185ce79ee1c9e0b57a64d4456c526a0a3afee636d3a65` |
| trained on | day1 + day2 + day3: 15 segments, dataset `sha256 114dd2614517…` (the table above) |
| MLflow runs | api-gateway `7b4baffe`, order-service `b8b2d2f6`, inventory-service `7e6d070b`, payment-service `47a3a81b` (the database stayed on the laptop; each run's settings and loss curves are in its `training.json`) |
| where | the GitHub Release `model-v1` of this repo, tagged on main after 8.3d |
| false alarms | on days it never saw: see "Leave one day out" above (missed); on its own days 1.29 / 1.98 / 1.82 % |

Checked before release: rebuilt with the days in another order, the same sha256; all 17 hashes in the manifest match
the unpacked files; the unpacked release scores day3 line for line like `out/day1-day2-day3`.

```bash
gh release download model-v1 -p 'model-v1.tar*'
shasum -a 256 -c model-v1.tar.sha256 && tar -xf model-v1.tar
uv run python evaluate.py --data data/normal/day3 --models model-v1
```
Serving (8.4) downloaded it with this sha256 as its pin (the `Dockerfile`) until `model-v2` (below).

### model-v2 (2026-12-23, step 8.7)
| | |
|---|---|
| file | `model-v2.tar`, 2,058,240 bytes, 18 files |
| sha256 | `a8620dd72a361d57095ae80d3b5a2eeda8a2e83fff13ee9390476e7cc9595641` |
| trained on | day1 + day2 + day3 + day4: 20 segments, dataset `sha256 4fe22910be50…`, with `features.yaml`'s `relative:` rule (latency-like features against their own last 30 min) |
| MLflow runs | api-gateway `22b2a19a`, order-service `96d76f4f`, inventory-service `056b20c1`, payment-service `dec37d3e` |
| alarm lines | api-gateway 0.01530, order-service 0.03363, inventory-service 0.01677, payment-service 0.02830 (best epochs 21 / 17 / 69 / 33) |
| where | the GitHub Release `model-v2` of this repo, tagged on the 8.7 branch (`ebb6c0d`) |
| false alarms | leave one day out over days 1–4: worst 2.55 % ([results](results/relative-lodo-2026-12-22/README.md)); the fresh day5: **1.57 %** against `model-v1`'s 7.23 % ([results](results/model-v2-day5-2026-12-23/README.md)) |
| chaos scenarios | **12 of 12** detected, median 76.8 s, detector only, no Gemini (2026-12-23); an alarm in the 5 min before 8 faults, more than `model-v1`'s 3–5, mostly the lab's cold start ([results](results/model-v2-chaos-2026-12-23/README.md)) |

Checked before release: `shasum -c` OK, the unpacked release scores day5 exactly like the trained folder (1.57 %), and `load_release` reads it with 120 steps of history. Serving pins it in the `Dockerfile` (step 8.7b).

## Serving (`serve.py`, step 8.4)
The detector, live: one pod in `opspilot-agent` that every 15 s (2 s after each quarter minute)

1. asks Prometheus for the last ~15 minutes of all 60 features: the queries in the **release's own**
   `features.yaml`, through the same `collect()` as the export, so the models get exactly the numbers they were
   trained on;
2. scores each service's newest windows **exactly as `evaluate.py` does** (the saved scaler, empty cells as in
   training, the error of the newest minute, `Detector.alarms` for 3 in a row). The false-alarm numbers above describe
   this code: a test compares serving's score with `evaluate.py`'s recipe at every step;
3. publishes **one `AnomalyDetected` per alarm**, when a service's alarm switches on, not every 15 s while it lasts.

Details that matter (ADR 0021 addendum 7):
- **It looks 15 s back** (`DELAY`, one scrape interval): the newest step it scores is complete in Prometheus. So an
  alarm comes at the earliest **47 s** after the first faulty point: 30 s until the third step in a row, 15 s back,
  2 s past the quarter minute. Measured on a replayed fault: 47 s (62 s when it looked 30 s back).
- **Catch-up:** each poll fetches enough history to look again at the last 20 steps (5 min). A slow poll, a missed one
  or a Prometheus outage shorter than that loses no alarm: the test polls once a minute and finds the same alarms,
  and survives an outage up to the last step it can reach back to.
- **Nothing lost while Kafka is away:** an undelivered event waits and goes out on a later poll (up to 100, then the
  oldest is dropped and logged). Delivered = stored by the broker (`acks=all`, idempotent producer).
- **After a restart** an alarm already on is reported again: better twice than never (the agent's triage merges
  alerts within 5 min).
- **Prometheus away** fails a poll (5 s per query at most), logged and counted; anything else is a bug: the poll
  thread stops, `/healthz/live` fails and Kubernetes restarts the pod, so it can't hide.
- **One pod** (`Recreate`): two would publish every alarm twice.

The event (Part B §B2.1's envelope, keyed by the incident in `opspilot.incidents`). This one is real, from the
local run in PROGRESS (every inventory-service number doubled in a replayed day2 segment; numbers shortened):
```json
{"eventId": "a9118772-…", "eventType": "AnomalyDetected", "aggregateId": "1880c7e0-…",
 "occurredAt": "2026-12-13T14:25:32.095791Z", "traceId": null, "version": 1,
 "payload": {"incidentId": "1880c7e0-…", "service": "inventory-service", "score": 0.1396, "threshold": 0.0121,
             "topSignals": [{"column": "inventory-service.pods_ready", "error": 0.182, "normal": 0.0000149, "ratio": 12228.7},
                            {"column": "inventory-service.memory_bytes", "error": 0.204, "normal": 0.000117, "ratio": 1749.7},
                            {"column": "inventory-service.requests_per_s", "error": 0.477, "normal": 0.000308, "ratio": 1548.3}],
             "windowStart": "2026-12-13T14:15:30Z", "windowEnd": "2026-12-13T14:25:15Z", "modelVersion": "model-v1"}}
```
`ratio` = this signal's error ÷ its usual error on normal data: how unusual it is, which is what the agent reads first.
(`pods_ready` tops it because the stand-in doubled every inventory column, the pod count too: a made-up fault, not
a real one. Chaos scenarios give real ones in 8.5.)

| Endpoint | What |
|---|---|
| `/healthz/live` | the poll loop is running and finished a poll in the last 2 minutes |
| `/healthz/ready` | the release is loaded and checked file by file against its manifest (`{"model": "model-v1"}`) |
| `/metrics` | Prometheus text: `anomaly_detector_score` / `_threshold` / `_alarm` per service, `_alarms_total`, `_polls_total{result}`, `_publish_failures_total`, `_pending_events`, `_dropped_events_total`, `_last_poll_ok_seconds`, `_last_poll_duration_seconds`, `_model_info{version}` (written by hand: 11 metrics need no library) |
| `/status` | the same as JSON, for a person |

Settings (environment): `MODEL_DIR` (`/models/model-v2` in the image), `PROMETHEUS_URL`, `KAFKA_BOOTSTRAP_SERVERS`,
`KAFKA_TOPIC` (`opspilot.incidents`), `PORT` (8090); the defaults are the cluster's addresses. Logs: one JSON line
each, with `incident_id` on an alarm. The Kafka client (librdkafka, C code) logs through Python too, so its lines are
JSON as well; it repeats "connect … failed" a few times a second while Kafka is away, so a repeat goes out once a
minute with a count (`OncePerMinute`).

**The image** (`Dockerfile`): Ubuntu 24.04 like the services' images, Python 3.11.18 from uv, only the main
dependencies and the `serve` group (no MLflow: `training.py` imports it only where a run is recorded), the release
downloaded with `ADD --checksum=sha256:a8620dd7…` (the build fails on any other file), user 10001, read-only root
filesystem. CI builds it for amd64 + arm64, scans it with Trivy and loads the release inside it as that user
(`images` workflow); on main it is published as `ghcr.io/harith935/opspilot-anomaly-detector:sha-<commit>`.

**In the cluster:** the chart [`deploy/helm/anomaly-detector`](../../deploy/helm/anomaly-detector/) in `opspilot-agent`
(closed by default; it may only be scraped by Prometheus and reach Prometheus and Kafka; Kafka's own rule lets it in).
The `chaos` workflow builds it from the checkout, loads it into the kind nodes and waits until it has polled
Prometheus (`deploy/k3s/detector-up.sh`), and at the end reports what it saw, the events read back from Kafka included
(`detector-report.sh`, in the `chaos-results` artifact). **It doesn't score the scenarios yet:** a score needs 10
minutes of complete data, and the lab's shoppers only run during a scenario (a few minutes each), so the traffic
features stay empty; `/status` lists the empty columns per service (`emptyInNewestWindow`, empty steps of 40).
Giving it the traffic it was trained under is step 8.5, which grades it on C01–C12.

**Locally, without a cluster:** `serve.py` with `MODEL_DIR` at an unpacked release, `PROMETHEUS_URL` at a stand-in
that replays a committed segment, and Kafka at a closed port (events wait, failures are counted): how 8.4 was first
run, see PROGRESS.

## Grading on the chaos scenarios (`grade.py`, step 8.5)
Does the model see the 12 faults of the chaos lab, how fast, and does it do better than the three SLO alert rules
(p95 latency, 5xx rate, saga time)? [ADR 0023](../../docs/adr/0023-grading-the-detector.md) set the rules before the
first graded run:
- the lab shops at least 12 min before each fault (the model needs 10 min of complete data) and keeps each fault in at
  least 7 min once it shows (the rules wait 5 min before they fire);
- **detected** = an alarm between the fault going in and 2 min after its revert; **time to detect** from the fault
  going in to that first alarm (each side includes its own waiting: 3 in a row, `for: 5m`);
- **right service** = the first alarm names the scenario's root cause (where that is one of the four services);
- an alarm in the 5 min before a fault is a **false alarm**, counted beside the result.

```bash
gh workflow run chaos -f grade=true          # 4 clusters × 3 scenarios, ~1.5 h; then the grade job's table
uv run python grade.py --run <C01-C03 folder> --run <C04-C06 folder> ... --out out/grades   # the same, locally
```
Each `--run` is one cluster's `chaos-results` folder: the runner's `Cxx.json` and `detector/` (the events read back
from Kafka, the rules' `ALERTS` history), as `detector-report.sh` saves them.

**The first graded run (2026-12-14): the model 11 of 12, median 64.1 s; the SLO rules 2 of 12, median 497.5 s.**
Table, raw results and what the table doesn't say:
[results/model-v1-chaos-2026-12-14/](results/model-v1-chaos-2026-12-14/README.md).

## Develop
```bash
uv run pytest -q && uv run ruff check . && uv run ruff format --check .
uv run pytest -q -m slow   # the model with a real amount of training (~2 min)
```
The tests use a stand-in Prometheus (a fake, and a small local web server), so no cluster is needed.
