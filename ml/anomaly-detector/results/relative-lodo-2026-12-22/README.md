# Leave one day out: latency judged against its own recent past (step 8.7a, 2026-12-22)

The test that [ADR 0021 addendum 9](../../../../docs/adr/0021-phase8-foundations.md) fixed **before it ran**. Phase 8's
open miss was the false-alarm rate on normal days: `model-v1` scored 8.59 % (any service) on day4, against a target
under 5 % (addendum 8). The diagnosis: most of those alarms mark real slowness on a slower CI runner during the
afternoon order-list wave. That slowness isn't a fault, and an absolute latency can't tell the two apart.

## The two recipes
Both run on the same days. Each segment's first 30 minutes are cut, so the numbers compare.
- **relative (new):** `latency_p95_s`, `latency_p99_s`, `order_list_p95_s`, `saga_p95_s` and `db_wait_s` each become
  `log((x + k) / (base + k))`, where `base` is the median of the feature's positive values in the 30 minutes before.
  This is `features.yaml`'s `relative:` section and `dataset.judged_against_recent`.
- **absolute (as `model-v1`):** the same features on their own scale.

Nothing else differs: the recipe, the epoch cap, patience and seed, the line (99.5th percentile of the validation
windows), the newest minute, and 3 in a row.

## The rule (from addendum 9, unchanged)
Train on three of days 1–4 and score the fourth, each day once, all four services.
**Pass = the relative recipe's any-service false-alarm rate is under 5 % on every held-out day** (the worst fold,
not the average).

## The result
| held-out day | recipe | api-gateway | inventory-service | order-service | payment-service | **any service** |
|---|---|---|---|---|---|---|
| day1 | relative | 0.42 % | 0.06 % | 0.00 % | 0.19 % | **0.67 %** |
| day1 | absolute | 0.00 % | 0.00 % | 0.00 % | 0.15 % | **0.15 %** |
| day2 | relative | 0.36 % | 0.29 % | 0.00 % | 0.27 % | **0.92 %** |
| day2 | absolute | 0.04 % | 0.00 % | 0.00 % | 0.27 % | **0.31 %** |
| day3 | relative | 0.86 % | 0.08 % | 0.04 % | 0.63 % | **1.61 %** |
| day3 | absolute | 0.06 % | 0.00 % | 0.08 % | 0.58 % | **0.71 %** |
| day4 | relative | 0.40 % | 0.42 % | 1.27 % | 0.54 % | **2.55 %** |
| day4 | absolute | 8.20 % | 3.67 % | 9.25 % | 0.27 % | **10.92 %** |

**Verdict: passed.** The relative recipe's worst held-out day is day4 at 2.55 % (mean 1.44 %). The absolute recipe's
worst is 10.92 % on the same day, so it fails the same rule.

**What it means:**
- **Each recipe is better on different days.** On the three days whose runners ran at a normal speed, the absolute
  recipe is quieter (0.15–0.71 % against 0.67–1.61 %). Judging a value against its own last 30 minutes makes ordinary
  ups and downs count a little.
- **Only one survives the slow day.** On day4's slow runner, the absolute recipe raised 569 alarm steps, with alarms
  up to 99 minutes long on api-gateway. The relative recipe raised 133.
- **The target is a ceiling on every day,** so the recipe that never goes far wrong is the one that meets it.
- **Not the same number as Phase 8's 8.59 %.** That was `model-v1`, trained on uncut days 1–3 and scored on all of
  day4. The absolute row here is that recipe again, trained and scored on the cut days. It gives 10.92 %, the same
  failure.
- **The worst moments.** In the relative folds, they are mostly the services' own restarts, GC and connection spikes,
  the kind of signal a real fault also moves. Per fold and service, they are in the reports below.

## What this does not show
The design was made after looking at all four days and one pilot fold (order-service and api-gateway on day4), so these
numbers are informed by the design. The unbiased tests are still to come:
- **A fresh normal day (day5).** Its rule was pushed before it ran.
- **The 12 chaos scenarios graded again** (detection ≥ 10 of 12 by ADR 0023's rules). Judging latency against its
  recent past could also hide a fault that builds slowly. The lab also stops its shoppers between scenarios, which
  the normal days never do (addendum 9 describes the expected effect).

## Files
- `rel/holdN.json`, `abs/holdN.json` are `evaluate.py`'s report for each fold (held-out day N). Per service: the line,
  the alarm steps, the false-alarm rate, and the worst moment with its three most-off signals.
- The days themselves are the committed `data/normal/day1` … `day4`.

To run a relative fold again (about 36 minutes on an M2), from `ml/anomaly-detector`:
```bash
# train.py applies the rule itself (features.yaml's relative: section) and drops each segment's first 30 minutes
PYTHONPATH=. uv run python train.py --data data/normal/day1 --data data/normal/day2 --data data/normal/day3 --out /tmp/rel-hold4
PYTHONPATH=. uv run python evaluate.py --data data/normal/day4 --models /tmp/rel-hold4
```
An absolute fold needs `model-v1`'s `features.yaml` (the one in the `model-v1` release) and the days with each
segment's first 120 rows cut.

How the test ran: from a clean copy of main at `a57bfb2`, on cut copies of the days. A check confirmed that the
repository's `judged_against_recent` produces the relative copies cell for cell (20 of 20 files).
