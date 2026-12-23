# The fresh normal day: `model-v2` on day5 (step 8.7b, 2026-12-23)

The unbiased test of step 8.7. Its rule was fixed in [ADR 0021 addendum 9](../../../../docs/adr/0021-phase8-foundations.md)
and pushed (`aa0052c`) before day5 was recorded.
- **The day:** run [51102720159](https://github.com/HARITH935/OpsPilot/actions/runs/51102720159), 5 segments on
  main `77064cd` (`data/normal/day5`).
- **The candidate:** the relative recipe trained on days 1–4. It was trained before day5's data was downloaded, and
  not changed after. Training: 20 segments, 24,021 rows, dataset `sha256 4fe22910be50`, 31 min on an M2.
- **Pass = the candidate's any-service false-alarm rate on day5 is under 5 %.**

## The result
| on day5 | api-gateway | inventory-service | order-service | payment-service | **any service** |
|---|---|---|---|---|---|
| **candidate → `model-v2`** | 0.38 % | 0.77 % | 0.10 % | 0.36 % | **1.57 %**: met |
| `model-v1`, as published | 3.34 % | 2.00 % | 4.92 % | 0.19 % | **7.23 %**: missed |

**Passed.** The candidate's bytes are released as `model-v2`: `model-v2.tar`, sha256
`a8620dd72a361d57095ae80d3b5a2eeda8a2e83fff13ee9390476e7cc9595641`. Unpacked, the release scores day5 exactly the
same (1.57 %).

**Why this day is a real test.** Day5's segment 3 was slow in the same way as day4's: gateway p95 median / 95th
0.032 / 0.159 s against day4's 0.034 / 0.174 s. That afternoon made `model-v1` alarm on day4 (8.59 %), and it made
it alarm here too (7.23 %; its worst moment is order-service at 21:10 UTC, `db_wait_s` far above normal). The
candidate's worst moments are GC and heap jumps (api-gateway, payment-service) and a short database wait. Its
longest alarm lasts at most 1 minute, except inventory's at 4 minutes.

**How the scored steps differ.** The relative recipe has no value for each segment's first 30 minutes, which serve
as history, so it scored 5,211 steps against `model-v1`'s 5,811.

## Still to come
`model-v2` replaces `model-v1` in serving only if the 12 chaos scenarios are still detected: **≥ 10 of 12** by ADR
0023's rules. The check is a graded run with the agent's model switched off (no Gemini quota), dispatched from the
`model-v2` branch before it merges. Addendum 9 also predicts an alarm early in each cluster's first warm-up, because
the lab stops its shoppers between scenarios. That run will measure it.

## Files
- `model-v2.json`, `model-v1.json`: `evaluate.py`'s reports.
- To repeat, from `ml/anomaly-detector`, with the release unpacked into `model-v2/`:
  `PYTHONPATH=. uv run python evaluate.py --data data/normal/day5 --models model-v2`.
