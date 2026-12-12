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
