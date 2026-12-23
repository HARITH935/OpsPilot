# Normal traffic: the detector's training data (step 8.1e, ADR 0021)

Each day is one simulated 24 h day of shopping on the chaos lab's cluster (three kind nodes, `values-chaos.yaml`),
played by the [`normal-traffic`](../../../../.github/workflows/normal-traffic.yml) workflow as 5 segments side by side.
Each segment has 5 h of data after a 15-minute warm-up that is not exported. A segment is two files:

- `<day>-segment<n>.csv.gz`: a row every 15 s, a column per feature of [`features.yaml`](../../features.yaml),
  an empty cell where Prometheus had no value
- `<day>-segment<n>.json`: the note: the run, the commit, the images, where in the day it starts, the exit codes

The files are committed exactly as the workflow made them (its artifacts last only 90 days).

| Day | Run | Commit / images | Segments (hour of the day) | Used for |
|---|---|---|---|---|
| day1 | [48698449721](https://github.com/HARITH935/OpsPilot/actions/runs/48698449721) (2026-12-11) | `72e5c3c` / `sha-fed36ac` | 0–5, 4.8–9.8, 9.6–14.6, 14.4–19.4, 19.2–24.2 | training + validation (8.2c) |
| day2 | [48959339629](https://github.com/HARITH935/OpsPilot/actions/runs/48959339629) (2026-12-12) | `83af8cd` / `sha-fed36ac` | the same | the false-alarm rate in 8.3b; from 8.3c training + validation (ADR 0021 addendum 4) |
| day3 | [48996394932](https://github.com/HARITH935/OpsPilot/actions/runs/48996394932) (2026-12-12) | `d72cae2` / `sha-fed36ac` | the same | the held-out day of 8.3c; then, with day1 and day2, training for the release (ADR 0021 addendum 5) |
| day4 | [49288140336](https://github.com/HARITH935/OpsPilot/actions/runs/49288140336) (2026-12-14) | `b8fd78d` / `sha-fed36ac` | the same | the held-out day of 8.6: `model-v1`'s false-alarm rate, **8.59 %, target missed** (ADR 0021 addendum 8) |
| day5 | [51102720159](https://github.com/HARITH935/OpsPilot/actions/runs/51102720159) (2026-12-22) | `77064cd` / `sha-7d129e8` | the same | the fresh day of 8.7b, rule fixed before the run: `model-v2`'s false-alarm rate **1.57 %** (target met); `model-v1` 7.23 % (ADR 0021 addendum 9) |

## day1, looked at before use
- **Clean:** in all 5 segments no 5xx, no 4xx other than 429, no open circuit breaker, no restart, no cancelled order,
  no payment-provider failure. Locust and the export both exited 0.
- **The day's shape:** the gateway's requests per second go from ~5 at night to ~59 at the peak and back. Where
  segments meet, they agree (9.1 → 9.8, 37.4 → 40.1, 59.5 → 59.0, 43.5 → 41.5 requests/s).
- **The autoscaler moved:** inventory-service ran 1–3 pods, order-service 1–2.
- **429s whenever the shop is busy** (in a few minutes of the night segment, most of the morning, all day long from
  10:00; ~12/s at the peak): the anonymous shoppers share one IP address and so one rate limit. The chaos lab has
  the same load, so it's part of normal there too.
- **Empty cells only in `order-service.order_list_p95_s`** (109 to 881 rows per segment, up to 3.6 h in a row at
  night: nobody lists orders between the waves, so there is no latency) and 6 rows of `order-service.saga_p95_s`
  (no order finished in that minute). What an empty cell means is decided in 8.2c.

## day2, looked at before use
- **Run on the same shop as day1:** the same images (`sha-fed36ac`), and between the two commits only the detector's
  own code and day1's files changed: no service, chart, load profile or workflow. So day2 differs from day1 only in
  the things a normal day differs in: which shopper does what, when the autoscaler moves, the CI machine.
- **Clean:** in all 5 segments no 5xx, no 4xx other than 429, no open circuit breaker, no restart, no cancelled order,
  no payment-provider failure. Locust and the export both exited 0.
- **The day's shape** as on day1: ~5 requests/s at night, ~59 at the peak. Where segments meet, they agree
  (9.0 → 9.8, 37.8 → 40.1, 58.9 → 59.1, 44.0 → 41.5 requests/s).
- **The autoscaler moved:** inventory-service ran 1–3 pods, order-service 1–2.
- **429s whenever the shop is busy** (~12/s at the peak), as on day1.
- **Slower at the peak in segment 3** (hours 9.6–14.6), with exactly day1's load: in its last hour the gateway's p95
  latency was ~61 ms (day1: ~33 ms), order-service's ~71 ms (~33 ms), inventory-service's ~5 ms (~2 ms). Still far
  below the 300 ms SLO. Each segment runs on its own CI machine, and near the peak the services run mostly on 1 pod
  close to its limit: the likely cause (not measured) is a slower machine, where a little less CPU shows up as much
  higher latency. In segment 4 the gateway's memory sat ~20 MB above day1's (~490–500 MB against ~467–479 MB). Both
  are normal, and both are outside anything day1 contains: what 8.3b's false-alarm rate measures.
- **Empty cells only where day1 had them:** `order-service.order_list_p95_s` (108 to 876 rows per segment, up to 3.6 h
  in a row at night) and 3 rows of `order-service.saga_p95_s`. Both are in `zero_when_empty` (8.2c), so they're read
  as 0 and no window is lost.

## day3, looked at before use
- **Run on the same shop:** the same images (`sha-fed36ac`); between day2's commit and day3's, outside the detector's
  code and docs only the export's install step changed (it no longer installs MLflow, #98). The shop, the load and
  the exported numbers are made the same way.
- **Clean in the recording:** in all 5 segments no 5xx, no 4xx other than 429, no open circuit breaker, no restart,
  no cancelled order, no payment-provider failure. The export exited 0 everywhere.
- **Locust exited 1 in segments 4 and 5**, a first. Segment 4: 1,771 × 503 and 42 × 504 among ~1.02 M requests,
  nearly all on the order list (`GET /api/orders?status=`). Segment 5: one 504 among ~538 k. **None of it is in
  the recording**: the gateway's 5xx share, which counts every response the gateway sends, is 0 in every row, and no
  breaker is open. They fell in the 15-minute warm-up, where segment 4 jumps from nothing to the day's peak (~58
  requests/s) on a cold cluster. The recording starts with what's left of that: order-service at 3 pods (never more
  than 2 on day1 or day2), back to 1 over its first 21 minutes, with a p95 of 100–150 ms in its first two. A real
  day doesn't start at its peak on a cold cluster, so this start is an artefact of how the data is made. It's kept
  exactly as exported, and 8.3c reports what it does to the false-alarm rate: 118 alarm steps in its first 30
  minutes; without them day3's rate is 9.86 % instead of 11.69 % (the slow peak after it is the main cause).
- **The day's shape** as before: ~5 requests/s at night, ~59 at the peak. Where segments meet, they agree
  (8.9 → 9.8, 38.5 → 40.1, 59.3 → 58.3, 43.5 → 41.5 requests/s). Inventory-service ran 1–3 pods, order-service 1–3
  (3 only at segment 4's start). 429s whenever the shop is busy.
- **Slower at the peak in segment 4** this time: for its first 3 hours the p95 latency was ~2.1–2.3× day1's under the
  same load (gateway ~89 ms against ~42 ms, order-service ~106 ms against ~47 ms; still under the 300 ms SLO), and
  the gateway's memory reached ~515 MB, above anything day1 or day2 showed (~500 MB at most). Segment 3, slow on
  day2, was as fast as day1's. The same kind of variation as day2's, on a different segment: what a held-out day is
  for.
- **Empty cells only where the other days had them:** `order-service.order_list_p95_s` (105 to 885 rows per segment,
  up to 3.6 h in a row at night) and 4 rows of `order-service.saga_p95_s`, both read as 0 (`zero_when_empty`).

## day4, looked at before use
- **Same shop:** the same images (`sha-fed36ac`); `main` at `b8fd78d`, the workflow unchanged.
- **Clean in the recording:** in all 5 segments no 5xx, no 4xx other than 429, no open circuit breaker, no restart,
  no cancelled order, no payment-provider failure (the one non-zero error column: inventory's cache errors, at most
  0.022/s in segment 5). The export exited 0 everywhere.
- **Locust exited 1 in segment 4**, as in day3: ~900 × 503/504 among ~1.02 M requests, mostly on the order list, in
  the 15-minute warm-up where the shop jumps to the day's peak on a cold cluster. None of it is in the recording.
  Order-service again ran 3 pods there.
- **Segment 3 was the slowest of all 20 segments so far:** gateway p95 median / 95th 0.034 / 0.174 s and order
  0.052 / 0.213 s, against 0.017-0.026 / 0.033-0.072 s (gateway) for segment 3 on days 1-3; the earlier worst was
  day3's segment 4 at 0.051 / 0.097 s. Where the false alarms are: see ADR 0021 addendum 8.

## day5, looked at before use (after the candidate was trained)
- **A newer shop:** images `sha-7d129e8` (days 1–4: `sha-fed36ac`), main at `77064cd`. The load (`loadgen/`,
  `values-chaos.yaml`), the workflow and the export are unchanged since day4.
- **Clean in the recording:** in all 5 segments no 5xx, no restart, no open circuit breaker. The one non-zero error
  column is the gateway's Redis errors, at most 0.018/s in segment 2. The export exited 0 everywhere.
- **Locust exited 1 in segment 4,** as in days 3 and 4 (the warm-up to the day's peak on a cold cluster).
- **Segment 3 was slow, as day4's was:** gateway p95 median / 95th 0.032 / 0.159 s and order 0.048 / 0.192 s (day4's
  segment 3: 0.034 / 0.174 and 0.052 / 0.213 s). So the fresh day held the kind of afternoon that made `model-v1`
  alarm, and it did again (7.23 %).
