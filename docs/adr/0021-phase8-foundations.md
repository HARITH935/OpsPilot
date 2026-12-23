# ADR 0021 — Phase 8 foundations: learn "normal" where the detector runs

- **Status:** Accepted (Harith, 2026-12-10)
- **Date:** 2026-12-10
- **Supersedes:** [ADR 0016](0016-publish-without-a-cloud-vm.md) decision 5 (the ≥ 24 h of normal telemetry from the
  Compose stack, overnight on the laptop or in a Codespace)

## Context
Phase 8 builds the anomaly detector of Part B §B4: an LSTM autoencoder that learns what *normal* telemetry looks like
and raises an alarm when the present doesn't fit. What B4 asks for:
- ≥ 24 h of normal Locust traffic with a daily pattern, at 15 s resolution, ≈ 12 features per service, min-max scaled;
  split 80/20 by time.
- Encoder 2 × 64 → latent 16 → decoder 2 × 64, windows of 40 steps (10 min).
- Threshold = the 99.5th percentile of the validation reconstruction error per service; an alarm after 3 breaches in a
  row; the top 3 contributing signals sent with it.
- Served by FastAPI polling Prometheus every 15 s, publishing `AnomalyDetected` to `opspilot.incidents`.
- MLflow runs + model registry; a weekly retrain CronJob; the model version on every alert.
- **Acceptance:** detects ≥ 10 of the 12 scenarios; false-positive rate < 5 % over 24 h of normal traffic.

Facts that shape it:
- **An autoencoder only knows the environment it learned.** The detector will be judged where the chaos lab and the
  Phase 13 benchmark run: the **CI kind cluster** (3 nodes, HPA, kube-state-metrics, `values-chaos.yaml` with 300,000
  old orders). The Compose stack differs in pod counts, limits, missing Kubernetes metrics and an empty order history.
  A model of Compose's "normal" would call the cluster's ordinary behaviour an anomaly.
- **"Normal" must include every load the scenarios use**, or the detector fires on a scenario's own shopping before
  the fault: 5–60 shoppers; order lists off, light (C03: 3, PENDING) or heavy (C06: 40, CONFIRMED).
- **The machines we have** ([GitHub Actions limits](https://docs.github.com/en/actions/reference/limits),
  [runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners),
  [Codespaces timeouts](https://docs.github.com/en/codespaces/setting-your-user-preferences/setting-your-timeout-period-for-github-codespaces),
  [Codespaces usage](https://docs.github.com/en/codespaces/troubleshooting/troubleshooting-included-usage)):

| Where | Limit | Cost |
|---|---|---|
| GitHub Actions (public repo) | a job runs at most **6 h**; 4 CPUs, 16 GB; 20 jobs at once | free, unlimited |
| Codespace | lives at most **12 h**, whatever the idle setting | 120 core-hours / month free (a 4-core day = 96) |
| The laptop | 8 GB; Docker freezes it ([ADR 0009](0009-lean-local-kubernetes.md)) | free, but unusable meanwhile |

- **No machine lives for a week**, so there is no MLflow server and no CronJob that would still exist next week.

## Decision
1. **Normal data comes from the CI cluster**, set up exactly as the `chaos` workflow sets it up (kind, 3 nodes,
   `values-chaos.yaml`, the observability stack), without Chaos Mesh. A new `normal-traffic` workflow, started by hand.
2. **One day in 5 parallel segments.** A matrix of 5 jobs, each playing its 4.8 h slice of one 24 h daily profile:
   ~24 h of data in ~6 h. Each job collects for 5 h (its slice plus a few minutes' overlap with the next), under the
   6 h cap with room for setup and export, and exports
   whatever it has even if something failed. The gaps between segments don't matter: the model only ever sees 10-min
   windows inside one segment. Five different CI machines are also the variety the detector will meet later.
   **A second run gives the independent 24 h** on which the false-positive rate is measured, and is never used for
   training or for the thresholds.
3. **The daily profile covers every scenario's load.** A Locust load shape in `loadgen/`, off by default (today's
   fixed loads stay): shoppers between 5 and 60 over the day, and the order-list share wandering slowly through none,
   light-PENDING and heavy-CONFIRMED. `LOADGEN_DAY_OFFSET` says where in the day a segment starts.
4. **Features: one file, used twice.** `ml/anomaly-detector/features.yaml` holds the PromQL of every feature: about 12
   per service from the metrics the dashboards already use (request rate, 5xx share, p50/p95/p99, heap, GC time, CPU,
   memory, restarts, Hikari active/pending, consumer lag, outbox backlog; saga outcomes for order, 429s for the
   gateway, cache hit ratio for inventory). Each is **summed over the service's pods**, so a pod added by the HPA
   doesn't create a new series. The export after collection and the serving poller both read this file, so training
   and serving compute exactly the same numbers. One CSV.gz per segment, from Prometheus' range API at 15 s steps.
5. **The dataset is committed** (2 × 24 h, a few MB of CSV.gz), with a note of the workflow run that made each file.
   Workflow artifacts expire after 90 days; the dataset is the evidence behind every number of Phases 8 and 13.
6. **One small model per service** (4 × B4's architecture), so which service is abnormal falls out of which model
   fires, and the top 3 signals are that service's own. Scaling is fitted on training data only and clipped when
   serving (not clipped after all: addendum 7). Validation = the last 20 % of each segment, so every part of the day is in both halves. Training runs on a
   CPU in minutes (~5,800 windows per service, 80 % of them for training), in CI or on the laptop (plain Python, no
   Docker).
7. **MLflow without a server:** a local file store while training (parameters, metrics, the model), uploaded with the
   run. The **registry is GitHub Releases**: `model-vN` holds the 4 models, the scalers, the thresholds, the MLflow
   run id and the dataset's hash. The serving image downloads a version with a checksum pin, the same way it fetches
   the OpenTelemetry agent. Every alert carries `model-vN`.
8. **Retraining is a workflow run by hand**, not a weekly CronJob: in CI the shop doesn't drift by itself, so a
   weekly run would retrain on nothing new. It is rerun when something changes what normal looks like (a new image,
   new limits). Revisited if a long-lived cluster ever exists.
9. **Serving as B4**, in `opspilot-agent`, with PyTorch on CPU (in the fixed stack). It runs in the `chaos` workflow
   next to the scenarios, so step 8.5 measures detection and time to detect on C01–C12, side by side with the three
   SLO alert rules (the static baseline B4 asks for). Two things are outside the fixed stack and will be asked for
   when they're needed: a Python Kafka client (8.4), and ONNX Runtime, only if PyTorch makes the image or the memory
   too big.

## Steps (docs/PROGRESS.md)
- 8.0 This ADR and the plan (docs only).
- 8.1a The daily load: a Locust load shape (5–60 shoppers, the order-list mix wandering), `LOADGEN_DAY_OFFSET`; unit
  tests; off by default.
- 8.1b `features.yaml` + the `normal-traffic` workflow (5 parallel segments, export to CSV.gz); collect 2 × 24 h;
  commit the dataset. (Split after the addendum below: 8.1b features + export, 8.1c the lab's stock, 8.1d the
  workflow on the new images, 8.1e the two days collected.)
- 8.2 `ml/anomaly-detector/`: windows, the split, scaling; the LSTM autoencoder; training with MLflow; unit tests.
- 8.3 Thresholds + top-3 attribution; the false-positive rate on the second day; release `model-v1`.
- 8.4 Serving: FastAPI polls Prometheus → `AnomalyDetected` on Kafka; image, chart, running in the `chaos` workflow.
- 8.5 ML vs the static rules on C01–C12 (≥ 10/12, time to detect); Phase 8 wrap-up.

## Consequences
- Free (public repo): no laptop, no Codespace hours, no LLM. A collection run takes 5 of the 20 job slots for ~6 h,
  so it's best started in the evening.
- The detector knows normal for the CI cluster only. Another environment (Compose, a cloud cluster one day) needs its
  own data and its own thresholds. Said plainly in the README.
- CI machines differ, and that noise is now part of normal: thresholds come out wider than on one dedicated machine.
  Good for the false-positive rate, possibly at the cost of sensitivity. Measured in 8.5, not assumed.
- **Time to detect may miss the 60 s target:** up to 15 s until the next scrape, a 1-min `rate()` that moves only
  gradually, then 3 breaches 15 s apart: roughly 30–90 s from fault to alarm. Measured and reported honestly; shorter
  windows are tried in 8.3 if needed.
- Phase 5 step 3 no longer feeds Phase 8: it keeps only the in-cluster Locust Deployment.

## Alternatives considered
- **Compose overnight on the laptop** (ADR 0016 decision 5): the wrong environment (false alarms on the cluster), the
  8 GB Mac freezes, and one attempt per night.
- **A Codespace:** 24 h in one go is impossible (12 h lifetime); a 2-core one (8 GB) can't hold the cluster and its
  observability; a 4-core day uses 96 of the 120 free core-hours of a month; and it still isn't the CI environment.
- **Sequential 6 h jobs in CI:** the same data in 4× the time. Continuity isn't needed by 10-min windows.
- **One 6 h job with the day sped up 4×:** cheaper, but every ramp is 4× steeper than a real day's, and "24 h of
  normal traffic" would no longer be true.
- **One model for all services:** fewer files, but a fault in one service moves another's inputs, and the top-3
  signals would mix services. Per service keeps "which service" a direct answer.
- **An MLflow server:** there is no machine to keep it on.

## Addendum (2026-12-10): the lab doesn't sell out
**Found while building 8.1b:** the shop holds 3,450 units of the nine products the shoppers buy, SKU-9 only 100. At
the day's average of ~30 shoppers about 2.3 orders a second go out, 1.5 items each: SKU-9 is gone in ~4 minutes, the
rest within ~20. From then on every order is cancelled `OUT_OF_STOCK`, and a 5 h segment would teach the detector
that this is normal. The chaos lab has the same problem more mildly (its 12 scenarios take ~45 min; 7.4b noted it),
and since 8.5 grades the detector there, normal data and the lab must stock the same way.

**Decision (Harith's choice, 2026-12-10):** a lab setting, like the order history of ADR 0020. inventory-service gets
the repeatable migration `R__lab_stock.sql` with the placeholder `LAB_STOCK`: 0 (the default everywhere) changes
nothing; above 0, every product but SKU-10 (the out-of-stock demo, 3 units) is raised to at least that many units.
It only ever raises stock, and bumps `version` so a reservation holding the old row retries. `values-chaos.yaml` sets
1,000,000 (5 h at the day's peak of 60 shoppers, without order lists, would use ~14,000 of one product), so both the chaos lab and the normal-traffic
runs never sell out. Step 8.1c; the tag bump and the setting come with the workflow in 8.1d.

**Rejected:** a script running an SQL `UPDATE` after `shop-up.sh` (no new image, but it changes the database from
outside the app, and a local `SHOP_VALUES=values-chaos.yaml` cluster wouldn't get it); collecting as is (most of
each segment would be cancellations).

## Addendum 2 (2026-12-11): MLflow keeps its runs in a local SQLite file
**Found while building 8.2c:** decision 7 says "a local file store". MLflow has moved on since: from 3.7 its default
store is a SQLite file (`sqlite:///mlflow.db`), and in 3.18.1 (the current version) the plain-files store refuses to
start ("in maintenance mode ... migrate to a database backend") unless `MLFLOW_ALLOW_FILE_STORE=true` opts out. The
light package `mlflow-skinny` can't use SQLite (no SQL support), only the full `mlflow` can, and that brings ~90
packages (scikit-learn, scipy, matplotlib, Flask, SQLAlchemy, docker ...). Tried in a throwaway environment first.

**Decision (Harith's choice, 2026-12-11):** the full `mlflow` with its default, one SQLite file per training output
(`<out>/mlflow.db`, artifacts next to it). Still no server and nothing that must stay on; `mlflow ui` on the laptop
shows every run's settings and loss curves. It lives in its own uv dependency group `train` (on by default for the
laptop and the `python-ml` CI job); the `normal-traffic` export runs with `--no-group train`, and serving (8.4) won't
install it. GitHub Releases stay the registry (decision 7 unchanged).

**Rejected:** `mlflow-skinny` with the plain-files store behind the opt-out flag: light, and the ADR's exact words, but
on a store MLflow has frozen and may drop, with no local UI.

## Addendum 3 (2026-12-12): the score is the error of a window's newest minute
**Found while building 8.3b:** B4 sets the threshold and "3 consecutive breaches" but not how a window's error becomes
one score. 8.3a averaged it over all 40 steps. On day1 (the training day, so optimistic) the detector then missed
the < 5 % target: 6.37 % of steps had some service alarming (inventory alone 4.73 %), with alarms up to 11 minutes
long. The cause was the averaging: one bad 15 s step (a long GC pause, a burst of DB connections) sits in 40 windows
in a row, so it lifts 10 minutes of scores. "3 in a row" can't filter a blip that already looks like 40 in a row,
and a new fault counts for only 1/40 of the score when it starts, which works against the 60 s time to detect above.

**Decision (Harith's yes, 2026-12-12):** the score is the reconstruction error of the window's **newest 4 steps**
(its last minute), averaged over the features. The model, its training and its 40-step input are unchanged: it still
reads and rebuilds the whole window, and only the error of the last minute counts. The threshold (99.5th percentile)
and each feature's normal error (for the top-3 signals) are computed on the same newest-4 scores. Each detector.json
records `newest_steps`. A detector.json without it is refused, so an old whole-window threshold can't be paired with
newest-step scores.

Same models, same day1, only the scoring changed (false-alarm rate per service: share of scored steps with the alarm
on):

| service | all 40 steps | newest 4 | newest 1 |
|---|---|---|---|
| api-gateway | 0.55 % | 0.10 % | 0.02 % |
| order-service | 0.95 % | 0.52 % | 0.14 % |
| inventory-service | 4.73 % | 0.28 % | 0.15 % |
| payment-service | 1.82 % | 0.10 % | 0.03 % |

**Rejected:**
- The newest step alone: fewer false alarms still, but one 15 s scrape decides the whole score, so a single noisy
  reading could breach. 4 steps is the balance between calm and fast.
- A settle period (no alarms in a fresh cluster's first minutes): with newest-4 scoring it helps little (order
  0.52 % → 0.46 %) and could hide a real fault. Revisited in 8.4 if day2 shows startup alarms.
- A higher quantile or more breaches in a row: both make the detector slower and less sensitive without removing
  the cause.

**Checked on day2, which no model trained on** (same models, same day): any service 32.44 % → 14.48 %; api-gateway
22.36 % → 13.13 %, inventory-service 11.14 % → 2.48 %, order-service 10.05 % → 4.87 %, payment-service 7.02 % →
0.19 %. The newest minute more than halves the false alarms on an unseen day too, so it stays. It doesn't reach the
target on its own: see addendum 4.

## Addendum 4 (2026-12-12): train on two days, measure on a third
**Found in 8.3b:** with day1's models, day2 missed the < 5 % target (14.48 %, any service). The alarms aren't spread
over the day: day2's segments 1, 2 and 5 are clean (under 1 % for every service). They sit in segment 3, where under
exactly day1's load the peak latency was ~2× day1's (gateway p95 ~61 ms against ~33 ms; still far under the 300 ms
SLO; likely a slower CI machine), and for the gateway in segment 4, where its memory sat ~20 MB above anything day1
showed. Normal behaviour, just not in day1: this decision's own warning ("CI machines differ, and that noise is now
part of normal") came true, and one day of 5 machines didn't cover it. Swapped round, models trained on day2 gave
1.26 % on day1: the wider day contains the narrower one.

**Decision (Harith's go, 2026-12-12):** collect a third normal day (day3, the same workflow), train on **day1 + day2**,
and measure the false-alarm rate on **day3**, which no model sees. B4's "≥ 24 h of normal traffic" still holds (48 h
now). Day2 changes from "the false-alarm day" to training data; the 80/20 split stays per segment, so validation
(and the threshold) now covers 10 machines instead of 5. The release (model-v1) comes after day3's number.

**Cost:** a wider normal can hide a fault whose only sign is what a slow machine also does (latency up ~2× at the
peak). Step 8.5 measures detection on C01–C12 and will show whether that happens; if it does, the likely answer is in the
features (e.g. latency relative to load), not in a narrower normal.

**Rejected:**
- Train on day1 + day2 with no held-out day: the false-alarm rate would be measured on data the models saw, and
  wouldn't be worth reporting.
- Narrow the features (drop memory, normalise latency by load) now: it would treat a symptom before knowing whether
  more data fixes the cause, and needs a new export and new data anyway.
- Report 14.48 % as the result: honest, but the fix is known and cheap (one more CI day, free on a public repo).

## Addendum 5 (2026-12-13): the false-alarm target is missed; reported, and the release trains on all three days
**Measured in 8.3c**, scored as serving will (newest minute, 3 in a row), any service:
- day1 + day2 → day3 (held out): **11.69 %**.
- Then each day had its turn as the held-out one ("leave one day out"). Fixed *before* those runs were seen: report the
  average and the worst. day1 + day3 → day2: 2.38 %; day2 + day3 → day1: 1.34 %. **Average 5.14 %, worst 11.69 %:
  the < 5 % target is missed.**
- 94 % of day3's alarm steps sit in one segment (segment 4: 54.82 % of its steps; the other four 0.52–1.38 %). It was
  the slowest of all 15 segments (p95 ~2.2× day1's at the same load) and the only one with 3 order-service pods; the
  alarms blame latency, `pods_ready`, memory and GC. Its cold start explains 118 steps; without it 9.86 %.

**Decision (Harith, 2026-12-13: "report it honestly, move on"):** no more normal days, no tuning towards the number.
The release (8.3d) trains on day1 + day2 + day3, so it has seen one slow peak; Phase 8's acceptance line
"FPR < 5 %" stays unchecked, with these numbers; 8.5 measures detection with this wider normal.

**Why not tune it:** a higher line or more breaches in a row would bring the number under 5 % on these three days by
making the detector deafer to exactly what a fault looks like (latency up, pods added). More varied data is what
fixed day2 (14.48 % → 2.38 % once day3 was in training); the honest gap is that 15 CI segments don't contain every
slow machine.

**The epoch cap stays 100**, decided before day3's number was seen, so models aren't chosen by their test result.
It was reached twice in 20 trainings (payment 96 of 100 on day1 + day2, order 99 of 100 on day1 + day3; the
release's models stopped at 18–97 epochs); a 300-epoch trial on payment stopped at 150 with a lower validation loss
but a higher line, so the cap isn't what limits the false-alarm rate.

**Rejected:**
- Collect more days until a fold passes: open-ended, ~6 h of CI each, and choosing when to stop by the result is the
  same mistake as tuning.
- Features that ignore cluster-wide slowness (latency relative to load or to the other services): may well be the
  real fix, but it's a redesign with a new export and new data. Noted for after 8.5, if detection shows the need.

## Addendum 6 (2026-12-13): the release's form (8.3d)
Decision 7 named what `model-vN` holds. Built in 8.3d (`release.py`), with three details it didn't say:
- **`features.yaml` goes in too**, with a `manifest.json` (each service's MLflow run id, alarm line and best epoch; the
  data's fingerprint and segment files; every file's sha256). The models only make sense with the exact queries they
  were trained on, so the version carries them, and serving (8.4) can tell when its own copy has drifted.
- **One plain `.tar`, reproducible:** no dates, no owner, a fixed order, so anyone can rebuild it from the committed
  data and the trained models and get the same sha256, the pin serving downloads with. Not gzipped: it saves 9.6 %
  here and its bytes depend on the zlib build.
- **Checked before it is written:** a model for every service in `features.yaml` and none other, their columns equal
  to `features.yaml`'s, and each `training.json`'s data fingerprint equal to the one recomputed from the committed
  days. The MLflow database is not released (it holds the laptop's paths); each run's settings and loss curves are
  already in its `training.json`.

`model-v1`: day1 + day2 + day3, 2,058,240 bytes, sha256 `8a78d188b64e9f31628185ce79ee1c9e0b57a64d4456c526a0a3afee636d3a65`,
published as a GitHub Release on main after 8.3d (Harith's yes, 2026-12-13).

## Addendum 7 (2026-12-13): serving (8.4)
`serve.py` + `opspilot_detector/serving.py`, one pod in `opspilot-agent`. What it decides that B4 and this ADR didn't:
- **It scores exactly as `evaluate.py` does**: the release's own `features.yaml` through the same `collect()`, the
  same scaling and empty cells, the newest minute's error (addendum 3), `Detector.alarms`. A test compares the two at
  every step of a day, so the false-alarm numbers of addendum 5 describe serving, not a cousin of it.
- **15 s back, 20 steps of catch-up:** every quarter minute (+ 2 s) it scores up to the step one scrape interval old,
  and fetches enough history to look again at the last 5 minutes. Earliest alarm: 47 s after the first faulty point
  (measured; 62 s when it looked 30 s back). A slow poll or a short Prometheus outage loses nothing.
- **One `AnomalyDetected` per alarm**, when it switches on, keyed by its `incidentId` in `opspilot.incidents`, in
  B2.1's envelope, with `modelVersion`. Undelivered events wait (up to 100, then the oldest is dropped and counted);
  after a restart an alarm that is already on is sent again (triage merges alerts within 5 min).
- **One replica, `Recreate`:** two pods would send every alarm twice. Prometheus errors fail a poll; any other error
  stops the poll thread, `/healthz/live` fails and the pod restarts.
- **Kafka client: confluent-kafka** (librdkafka; Harith's yes, 2026-12-13): `acks=all` + idempotent producer, the
  client most used from Python. Its C-side log is routed into the JSON log, repeats once a minute with a count.
  Metrics are Prometheus text written by hand (11 lines of format, no library).
- **The image** downloads the release by its sha256 pin and has no MLflow (imported only where a run is recorded).
  `opspilot-agent` is a new namespace (restricted, default-deny); the chart's NetworkPolicy lets it be scraped by
  Prometheus and reach Prometheus and Kafka; Kafka's own policy now takes a list of client namespaces. The image has
  no pip (unused, and its own copies of urllib3 / msgpack failed Trivy).
- **In the chaos lab it runs but can't score yet:** its first CI run polled fine (13 polls, 0 failed) with every score
  empty. A score needs 10 minutes of complete data; the lab's shoppers start with each scenario and stop after it, so
  the traffic features are empty most of the time. So the workflow waits for a poll, not a score, and `/status` names
  the empty columns. Running the scenarios under the traffic the detector was trained on is part of 8.5.

**No clipping** (Harith, 2026-12-13; replaces that part of decision 6). Decision 6 said values outside the training
range are clipped when serving. 8.3's evaluation never clipped, so its false-alarm rate is for unclipped scores, and
serving stays that way: what was measured is what runs. Clipping would make a value at 10× its normal maximum look the
same as one just above it: maybe fewer false alarms from harmless new highs, but a big fault would look small, and
addendum 5's numbers would have to be measured again.

## Addendum 8 (2026-12-14): one more normal day, with the rule written down first (8.6)
**Why this reopens addendum 5:** Harith, 2026-12-14: finish Phase 8 properly. Addendum 5 rejected "more days until a
fold passes" because stopping by the result is the same mistake as tuning. This is one day, with the rule fixed here,
before it exists.

**The rule (fixed before the run starts):**
- Collect exactly one more day, `day4`, with the unchanged `normal-traffic` workflow (`hours=5`, 5 segments), from
  `main`. Nothing in the load, the chart or the features changes. The workflow can't make a runner slow or add order
  pods: those depend on the machine each segment lands on, so day4 is another draw from the same conditions, not a
  designed stress.
- Score `model-v1` (day1 + day2 + day3, sha256 `8a78d188…`) on day4 with `evaluate.py`, as serving scores it. No model
  has seen day4. **Pass: any service's false-alarm rate < 5 %** (the same "any service" measure as addendum 5).
- **No second extra day, whatever the result.** No change to the threshold, the breaches in a row, the epoch cap or
  the features before this number is seen.
- If it passes: Phase 8's line is checked, with day4's number *and* addendum 5's (the earlier miss stays in the record).
  If it fails: reported again, Phase 8 stays closed with the miss, and the feature redesign (addendum 5, "Rejected")
  is the only road left, a new step for after Phase 9.
- Either way day4 is then committed and a `model-v2` (days 1-4) may be released by the same recipe as 8.3d. That's
  a separate step: it changes the detector serving uses, so it needs Harith's yes.

**What a pass would and wouldn't show:** one unseen day under 5 % says the models cope with the variation of four
days, not that they always will. That is the honest size of the claim.

### Result (2026-12-15): day4 scored with `model-v1`, **8.59 %, target missed**
Run 49288140336, 5 segments, 5,810 scored steps (24.2 h), scored as serving does (`evaluate.py`, newest minute, 3 in a
row). Per service: api-gateway 4.48 %, inventory 1.67 %, **order 6.82 %**, payment 0.17 %; **any service 8.59 %**.
By the rule above this is a miss, and the rule's consequences apply: no second extra day, no tuning.
- **The same shape as day3:** 355 of the 499 alarm steps (71 %) are in one segment, segment 3 (hours 9.6-14.6; 30.55 %
  of its steps), then segment 4 with 101 (8.69 %); segments 1, 2 and 5 are at 2.67 / 0.52 / 0.52 %.
- **That segment was the slowest of all 20:** gateway p95 median 0.034 s and 95th 0.174 s (segment 3 on days 1-3:
  0.017-0.026 / 0.033-0.072); order 0.052 / 0.213 s. Another slow-machine draw, not a change in the shop: the
  alarms blame latency, `db_wait_s`, `pods_ready` and GC, as on day3.
- **What this says about the three days:** the false-alarm rate depends on how slow the machine of the busiest
  segments is, and every extra day brings a slower one than the models have seen (4.48-6.82 % here after training on
  the previous worst). Four days of 20 segments don't bound it. This is the evidence for the "Rejected" feature
  idea of addendum 5 (judge a service against the cluster's own speed, not an absolute latency), which is now the
  only road left and a new step for after Phase 9.
- **Not done, on purpose:** no retraining on day4 to look better. A `model-v2` on days 1-4 would be a real release
  step (it has now seen the slowest machine), but its day4 number would be a training score; it needs Harith's yes
  and gets no new held-out day.


## Addendum 9 (2026-12-22): what the normal days' alarms are, and latency judged against its own recent past (8.7)
**Why this reopens Phase 8:** Harith, 2026-12-22: "find solution and finish the work", then "go" to a plan whose
second step is this. Addendum 8 named the road: judge a service against the cluster's own speed, not an absolute
latency.

**What the false alarms are** (looked at after addendum 8, on the committed days with `model-v1`):
- **The mechanism.** The daily load's CONFIRMED order-list wave (11:00–19:00, peak at 15:00, 3 in 4 requests a list;
  `loadgen/daily.py`) is C06's load. Every list counts the ~270k CONFIRMED orders (`ORDER_HISTORY_SEED=300000` and the
  total that a Spring Data `Page` counts). At the wave's peak the database is near its limit, and near its limit a
  slightly slower runner makes a much slower shop.
- **Same load, different runners.** Order-list p95 in minutes 270–300 of segment 3 was 33 / 60 / 37 / 214 ms on days
  1–4. In the first hour of segment 4 it was 48 / 45 / 106 / 111 ms. Day4's segment-3 runner was only ~1.5× slower in
  its quiet first hour: the gateway's CPU was 0.067 cores against 0.042–0.047 at the same 40 requests/s, and
  inventory's p95 was 1.7 ms against 1.0–1.2.
- **Day4's alarm steps, by the order list's p95 at the step** (any service): no lists 65 of 2,095 (3.10 %); under
  50 ms 22 of 2,328 (0.95 %); 50–100 ms 37 of 742 (4.99 %); 100 ms or more 375 of 645 (58.14 %). So **75 % of the
  alarm steps lie in the 11 % of the day when the list took 100 ms or more**. On the rest of the day, 124 of 5,165
  steps alarm (2.4 %).
- **So most of these alarms mark real slowness.** A normal day on a slower runner reached a p95 of 214 ms (275 ms in its
  worst 10 minutes; the SLO is 300 ms). The detector is right that the shop is slow; the slowness just isn't a fault.
  The same mechanism explains main's C06 failure of 2026-12-21 ("overloaded before the fault").
- **Why more data or a higher line can't fix an absolute latency.** In the graded run, C03 (a dropped index) raised the
  order list's p95 from 1.6 ms to ~21 ms (`C03.json`). That is less than a normal afternoon on a slow runner, but
  ×13 against its own recent past.

**The idea:** judge the latency-like features against their own recent past instead of on a fixed scale.
- **The formula.** `value_t = log((x_t + k) / (base_t + k))`, where `base_t` is the median of x's positive values in
  the 120 steps (30 min) before t, or 0 when fewer than 20 of them are positive.
- **Which features, and k.** k is 5 ms for the HTTP latencies (`latency_p95_s`, `latency_p99_s`, `order_list_p95_s`),
  0.5 s for `saga_p95_s` and 1 ms for `db_wait_s`. All other features stay as they are.
- **Positive values only,** because 0 there means "nothing happened": no request, the gap between waves, or the lab's
  idle time between scenarios.
- **Why k.** It softens small numbers, so a quiet hour's 2 → 4 ms doesn't count as ×2.
- **A step without 30 minutes of history has no value** (a gap). In training that is each segment's first 30 minutes;
  serving would fetch 30 more minutes of history.

**A pilot, declared.** Scratchpad copies of the four days, transformed this way, with each segment's first 30 minutes
cut (a raw copy was cut the same way). order-service and api-gateway were trained on days 1–3 with the unchanged recipe
and scored on day4:

| features | api-gateway | order-service | either |
|---|---|---|---|
| unchanged | 8.20 % | 9.25 % | 10.52 % |
| judged against their recent past | 0.40 % | 1.27 % | 1.63 % |

Day4 had already been looked at, and this was 2 of 4 services. The pilot only decided that the test below is worth
running.

**The rule (fixed here, before the run):**
- **The test: leave one day out over days 1–4.** Train on three days, score the fourth, each day once, all four
  services.
- **What stays fixed:** the recipe, the epoch cap, patience and seed, the line (99.5th percentile), the newest minute and
  3 in a row. The transform and its constants stay exactly as above.
- **Both recipes run on the same cut days,** so their numbers compare.
- **Pass:** with the new features, the any-service false-alarm rate is **under 5 % on every held-out day** (the worst
  fold, not the average).
- Nothing above changes once a fold has been seen. Whatever the result, it is reported next to addenda 5 and 8.
- **What a pass would not show.** The design was made after looking at all four days and one pilot fold, so these
  numbers are informed by the design. The unbiased tests are a fresh normal day (day5) and the 12 scenarios graded
  again (detection ≥ 10 of 12 by ADR 0023's rules). Both are CI runs, and a `model-v2` would change the detector that
  serving uses, so each waits for Harith's yes.
- **If it fails,** the road left is the normal day itself: a peak that leaves the database headroom, or an order list
  that doesn't count 270k rows. That needs new normal days, which is Harith's call.

**Result (2026-12-22): passed.** The relative recipe's any-service false-alarm rate on each held-out day:

| held-out day | day1 | day2 | day3 | day4 |
|---|---|---|---|---|
| any service | 0.67 % | 0.92 % | 1.61 % | 2.55 % |

The worst fold is 2.55 % against a limit under 5 %, and the mean is 1.44 %. Per service and the absolute recipe on
the same cut days: [results/relative-lodo-2026-12-22](../../ml/anomaly-detector/results/relative-lodo-2026-12-22/README.md).

**The day5 rule (Harith's "ok" of 2026-12-22, fixed here and pushed before the run starts):**
- **The day:** `normal-traffic` dispatched with day `day5` and 5 hours per segment, on main. The load is unchanged since
  day4 (`loadgen/`, `values-chaos.yaml`, the workflow and the export have no commit since day4's `b8fd78d`). The
  shop is main's, with three service commits since day4, among them the Tomcat pin of ADR 0008 addendum 1.
- **The candidate:** the relative recipe trained on days 1–4, all four services. Everything fixed above stays fixed.
  It is trained while day5 runs, before day5's data is looked at, and not changed after.
- **Pass:** the candidate's any-service false-alarm rate on day5 is **under 5 %**. One day, no second day, no tuning.
  `model-v1` on day5, scored as published, is reported beside it.
- **If it passes,** the candidate's bytes become `model-v2` (release, serving's pin, own PR). The 12 scenarios are then
  graded again with it: detection ≥ 10 of 12 by ADR 0023's rules, in the next graded run, after Gemini's daily reset.
- **If it fails,** it is reported, `model-v2` is not released, and the road above (the normal day itself) is Harith's
  call. Either way day5's data is committed beside days 1–4.

**How the regrade runs (2026-12-23, recorded before day5's data was downloaded; the criterion is unchanged).**
- **What was noticed.** The lab starts its shoppers for each scenario and stops them after it (`chaos/opspilot_chaos/traffic.py`).
  So at a cluster's first warm-up, a latency has no positive value in the 30 minutes before. `base` is then 0 for
  about 5 minutes (until 20 positive steps exist), and an ordinary 20 ms reads `log(25/5) ≈ 1.6`. The normal days
  never held this case, because their traffic never stops. Expected effect: an alarm early in each cluster's first
  warm-up, 12 minutes before its first fault. Later scenarios have the previous one's traffic as history.
- **Not tuned away.** Changing the transform now would void the test above. The regrade measures the effect, and the
  report states it.
- **So the regrade runs on its own,** with `grade` ticked and the new `llm` box unticked. The agent's kill switch stays
  on, so the run spends no Gemini quota. It is dispatched from the `model-v2` branch before that branch merges.
  Detection ≥ 10 of 12 by ADR 0023's rules decides whether it merges.
- **The agent's next graded run keeps `model-v1`,** the detector of its runs 1–3, so it measures 9.9 alone. Gemini's
  quota stays the same as planned: one graded run with the model on.

**Day5 result (2026-12-23): passed.** The candidate was trained from `b89be41` before day5 was downloaded (dataset
`4fe22910be50`). On day5 its any-service false-alarm rate is **1.57 %** (api-gateway 0.38, inventory 0.77, order 0.10,
payment 0.36 %). `model-v1`, scored as published, gets 7.23 %. Day5's segment 3 was slow like day4's (gateway p95
median 0.032 s), so the day held the case that made `model-v1` fail. The candidate's bytes are `model-v2`
(`model-v2.tar`, sha256 `a8620dd7…5641`). It replaces `model-v1` in serving only if the detector-only regrade
detects ≥ 10 of 12 ([results](../../ml/anomaly-detector/results/model-v2-day5-2026-12-23/README.md)).

**Regrade result (2026-12-23): 12 of 12, passed.** `chaos` 51324848977 on `5d1a0eb`, `llm` off (the agent's counters:
0 calls, 0 tokens). `model-v2` detected all 12 (median 76.8 s; first alarm on the root service 6 of 11; `model-v1` on
the same lab the same day: 12, 71.7 s, 7 of 11), so it replaces `model-v1` in serving with PR #158. Looked at after
grading, the grades left as graded:
- **8 scenarios had an alarm in the 5 minutes before the fault** (`model-v1`: 3–5 in six runs). 4 are the clusters'
  first scenarios, the case foreseen above, but **its timing was foreseen wrong:** the detector can't score before its
  window is full, so the alarm came at the first moment it could (10 min 41 s–10 min 55 s in, ~70 s before the fault),
  not 12 minutes before. 3 are the inventory warm-up pattern `model-v1` has too (C06, C08, C09); 1 is new (C11,
  api-gateway p99). The saved events keep only the top three signals, so the relative latencies are the likely cause,
  not a proven one (`model-v2` also trained on one more day).
- **An early alarm can hide a later right one:** an alarm that stays on sends no new event (C08: the first event in the
  fault was api-gateway's at 238 s).
- **Not changed after seeing this.** On normal, continuous traffic (day5) `model-v2` is the quieter model (1.57 % vs
  7.23 %). The lab's cold start every scenario is where it is noisier; shoppers that keep running between scenarios,
  or a longer warm-up, would remove that without fitting the exam: a lab change for a later step
  ([results](../../ml/anomaly-detector/results/model-v2-chaos-2026-12-23/README.md)).
