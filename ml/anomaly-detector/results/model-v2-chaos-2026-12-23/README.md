# `model-v2` on the 12 chaos scenarios — the detector-only regrade of 2026-12-23 (step 8.7c)

The anomaly detector with `model-v2` (judged against its own last 30 minutes, ADR 0021 addendum 9) and the three SLO
alert rules, side by side on C01–C12, graded by the rules of [ADR 0023](../../../../docs/adr/0023-grading-the-detector.md).

- **Run:** [`chaos` 51324848977](https://github.com/HARITH935/OpsPilot/actions/runs/51324848977) (`grade: true`,
  `llm: false`; four kind clusters in parallel, 3 scenarios each; 2026-12-23 11:49–13:15 UTC), all jobs green
- **Code:** branch `feat/8.7-relative-latency` at `5d1a0eb` (PR #158); the image of `model-v2`, sha256 `a8620dd7…`.
  All 73 alarm events of the run carry `"modelVersion":"model-v2"`.
- **No Gemini:** `AGENT_LLM_OFF: true` in all four chaos jobs; the agent's own counters at the end: 0 calls, 0 tokens,
  44 refused by the kill switch. The agent's folders are left out here: with the LLM off they grade nothing.
- **Lab:** 720 s of shopping before each fault, each fault held ≥ 420 s once its signal showed, all 12 scenarios passed
  (C07 too, whose fault did not take in the graded runs of 2026-12-22 and 2026-12-23)

## The pass rule, written before the run
Detected in **≥ 10 of 12** → PR #158 (serving `model-v2`) may merge once CI is green; fewer → `model-v1` stays
(ADR 0021 addendum 9, "How the regrade runs", 2026-12-23, before day5 was read).

## The result: 12 of 12, the rule is met
| | `model-v2` (this run) | `model-v1`, same lab, same day ([graded run 51315347526](../../../../agent/results/chaos-2026-12-23/)) | `model-v1`, six graded runs 2026-12-14…23 |
|---|---|---|---|
| Detected | **12 of 12** | 12 of 12 | 11–12 of 12 |
| Median time to detect | 76.8 s | 71.7 s | 64.1–79.5 s |
| First alarm on the root-cause service | 6 of 11 | 7 of 11 | 4–7 of 11 |
| An alarm in the 5 min before a fault | **8** | 3 | 3–5 |
| SLO rules, detected | 3 of 12 | | 2–3 of 12 |

Per scenario: [grades/grades.md](grades/grades.md), the numbers in [grades/grades.json](grades/grades.json).

| Scenario | Root cause | `model-v1` (graded run, same day) | `model-v2` (this run) |
|---|---|---|---|
| C01 | payment-service | 72.4 s, payment-service ✓ | 95.2 s, payment-service ✓, alarm before |
| C02 | inventory-service | 70.2 s, inventory-service ✓ | 59.2 s, inventory-service ✓ |
| C03 | order-service | 72.2 s, order-service ✓, alarm before | 72.2 s, inventory-service ✗ |
| C04 | payment-service | 94.1 s, order-service ✗ | 105.2 s, payment-service ✓, alarm before |
| C05 | order-service | 73.1 s, order-service ✓ | 64.2 s, order-service ✓ |
| C06 | order-service | 71.2 s, api-gateway ✗ | 97.4 s, payment-service ✗, alarm before |
| C07 | inventory-service | 8.6 s, payment-service ✗, alarm before (fault did not take) | 339.2 s, order-service ✗, alarm before |
| C08 | inventory-service | 66.4 s, inventory-service ✓ | 238.3 s, api-gateway ✗, alarm before |
| C09 | redis | 50.2 s, api-gateway, alarm before | 60.2 s, api-gateway, alarm before |
| C10 | api-gateway | 65.1 s, api-gateway ✓ | 71.4 s, api-gateway ✓, alarm before |
| C11 | order-service | 74.1 s, api-gateway ✗ | 73.2 s, api-gateway ✗, alarm before |
| C12 | payment-service | 73.1 s, payment-service ✓ | 80.3 s, payment-service ✓ |

## What the table does not say (looked at after grading; the grades are left as graded)
1. **More alarms before a fault: 8, where `model-v1` had 3–5.** Each was looked at (service, score over threshold,
   top signals, time into the warm-up):
   - **4 are each cluster's first scenario** (C01, C04, C07, C10), 10 min 41 s–10 min 55 s into the warm-up. An
     alarm there was expected and written down before the run: the lab stops the shoppers between scenarios, so a
     cluster's first warm-up has no recent history to be judged against. **The timing was predicted wrong:** the ADR
     said early in the warm-up, 12 min before the fault. But the detector can't score before its 10-minute window is
     full, so the alarm came at the first moment it could, about 70 s before the fault, while the window still held
     the first minutes without history. The top signals (the three furthest from their normal, all the event keeps)
     are mostly a JVM starting to serve (inventory-service `memory_bytes`, `cache_errors_per_s`), with a latency
     among them in C04 and C10. So the relative latencies are a likely cause, not a proven one: `model-v2` also
     differs from `model-v1` in its training days (1–4, not 1–3) and thresholds. In six runs `model-v1` alarmed
     before C01 and C10 never, before C04 once, and before C07 every time (its cluster has the pattern of the next
     point as well).
   - **3 are the warm-up pattern `model-v1` has too** (C06, C08, C09): inventory-service at the first moment it can
     score, `memory_bytes` / `pods_ready` / latency on top. `model-v1` alarmed before C08 in 5 of 6 runs, before C09 in
     6 of 6 and before C06 in 3 of 6 (the 2026-12-14 README, note 1, describes the same pattern). C06 also has a payment-service alarm
     158 s before, 2 % over its threshold.
   - **1 is new: C11**, api-gateway `latency_p99_s`, 287 s before the fault (7 min 13 s into the warm-up). No
     `model-v1` run had it.
2. **An early alarm can cost the right answer later.** An alarm that stays on sends no new event, so a scenario whose
   root service was already alarming is "detected" only by a later alarm elsewhere. C08: inventory-service switched on
   77 s before the fault, and the first event inside the fault was api-gateway's at 238 s (`model-v1` the same day:
   inventory-service at 66 s). C07 (inventory on 66 s before, first event order-service at 339 s) looks the same.
3. **Normal traffic and the lab differ.** On day5, a whole day of normal traffic never seen in training,
   `model-v2` alarmed 1.57 % of the time and `model-v1` 7.23 % ([model-v2-day5-2026-12-23](../model-v2-day5-2026-12-23/)).
   The lab is harder on `model-v2` in one way only: its shoppers start from zero every 21 minutes, so the history the
   relative signals need is short or missing exactly at the moment the warm-up ends. The pass rule is not changed after
   seeing this, and nothing is tuned to these 12 scenarios.
4. **For the agent:** graded runs with `model-v2` will start more incidents before the fault than `model-v1` did, the
   same kind of noise as before, more often. A way to take it away without fitting the exam is a longer warm-up or
   shoppers that keep running between scenarios (a lab change, for a later step), not a new threshold.
5. **C07's fault took this time.** It failed twice in a row on the graded runs (consumer lag 11, then 5, under the 20 it
   needs). So the lab's C07 is unreliable, not broken; still to look into.

## Folders
`C01-C03/` … `C10-C12/` are each cluster's `chaos-results` artifact without the agent's folders: the runner's `Cxx.json`
(times, signal values) and `detector/` (the events read back from `opspilot.incidents`, the rules' `ALERTS` history,
the detector's final `/status` and `/metrics`, its log). Grade them again (the same table, checked):
```bash
cd ml/anomaly-detector
uv run python grade.py --run results/model-v2-chaos-2026-12-23/C01-C03 --run results/model-v2-chaos-2026-12-23/C04-C06 \
  --run results/model-v2-chaos-2026-12-23/C07-C09 --run results/model-v2-chaos-2026-12-23/C10-C12 --out /tmp/grades
```
