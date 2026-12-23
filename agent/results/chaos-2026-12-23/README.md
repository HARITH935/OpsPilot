# The agent on the 12 chaos scenarios: the fifth graded run, 2026-12-23 (step 9.9c)

The agent after step 9.9 ([ADR 0035](../../../docs/adr/0035-still-out-of-normal.md)): "transient" is allowed only once
the alarm's signals are back to normal or recovering. This is the valid measure of 9.9. The fourth run
([chaos-2026-12-22](../chaos-2026-12-22/README.md)) was spoiled by Gemini's daily quota. Graded by the same rules as
runs 1–4 ([ADR 0027](../../../docs/adr/0027-grading-the-agent.md)).

- **Run:** [`chaos` 51315347526](https://github.com/HARITH935/OpsPilot/actions/runs/51315347526) (`grade: true`,
  four kind clusters in parallel, 3 scenarios each), 11:00–12:21 UTC.
- **Code:** main at `4c52ee0`, dispatched from the branch `run/graded-9.9c` at that commit. Since 9.9's merge only a
  CI check script changed, so the agent, the lab and the detector are run 4's.
- **Detector:** `model-v1`, the detector of runs 1–4, so this run measures 9.9 alone (ADR 0021 addendum 9).
- **Model:** `gemini-3.5-flash-lite` (free tier), temperature 0, a fixed seed. Incident memory on.
- **Quota:** nothing else used Gemini that day before this run. 161 model calls were made. One was refused with a 429
  at 11:26 UTC, a short per-minute limit with four clusters asking at once: every later call was answered. 4
  questions were refused by the per-look token budget, as designed.
- **The lab failed C07 again:** consumer lag never rose above 20 (it peaked at 5). C07 has now failed to show its
  fault in two runs in a row, after passing in runs 1–3. That is a lab problem to look at, not the agent's.
- **The detector (`model-v1`):** **12 of 12** detected, median 71.7 s ([grades/grades.md](grades/grades.md)), its
  sixth sample.

## The result, beside runs 1–4
| | Run 1 | Run 2 | Run 3 | Run 4 (quota) | **Run 5 (this)** |
|---|---|---|---|---|---|
| **Correct** | 2 | 3 | 3 | 2 (not valid) | **3 (C01, C05, C10)**; target ≥ 8: **missed** |
| The right root service | 7 | 10 | 7 | 4 | **9** |
| Diagnosed / escalated | 10 / 1 | 8 / 4 | 9 / 2 | 3 / 8 | 10 / 2 |
| Wrong answers "transient" (diagnosed) | – | – | 4 | – | 2 (C06, C09) |
| Graded incidents opened by an alarm before the fault | 4 | 5 | 2 | 4 | 3 |
| Cited evidence ids found | 115 of 115 | 100 of 100 | 107 of 107 | 85 of 85 | 144 of 144 |
| Every incident | 18, 660 157 tokens | 16, 1 660 638 tokens | 18, 2 025 375 tokens | 16, 892 483 tokens | 17, 3 617 801 tokens, 161 calls |

Per scenario: [grades/agent-grades.md](grades/agent-grades.md).

## What 9.9 did (looked at after grading; the grades are left as graded)
1. **The gate fired where it should.** In 3 of 17 incidents an alarmed signal was still out of normal and not
   recovering, so "transient" was not offered. None of those three ended "transient".
2. **"Transient" mistakes fell from 4 (run 3) to 2,** but the other wrong categories rose. C02 became
   resource_saturation (truth: code_bug), C08 dependency_down (resource_saturation), C11 config_error (transient) and
   C12 faulty_release (external_dependency). The score did not move.
3. **The two "transient" mistakes show the design's two limits:**
   - **C06:** every alarmed signal read "back to normal", but its normal band was the 10 minutes before the first
     alarm, which already held the warm-up's spikes (gateway p99 "normal" from 9.6 ms to 710 ms). A band can only
     be as clean as the minutes before the alarm.
   - **C09:** Redis scaled to 0. By the second look the gateway's Redis errors were "recovering (more than halfway
     back)", and `pods_ready` is a start-up signal that the gate leaves out on purpose. The model even named Redis
     ("the redis cache was restarted") but called it transient, with inventory-service as the root.
4. **Right service, wrong kind.** 9 of 12 root services were right, second only to run 2's 10. The miss is mostly
   in the category: which kind of fault it is.

## What five runs say
2, 3, 3, (spoiled), 3 of 12. Each round of general fixes changed which mistakes the model makes, not how many. The
plumbing is sound: every cited id is real, nothing unreviewed becomes a diagnosis, refusals end escalated, the gate
works. What stays below target is the model's choice of category from the first evidence it sees. With a free-tier
Flash-Lite model and one graded run per day of quota, that is where Phase 9's measurable limit is.

## Folders
As in runs 1–4: `C01-C03/` … `C10-C12/` are each cluster's `chaos-results` artifact; `grades/` is the grade job's.
The logs stay out of Git. To grade them again:
```bash
cd agent
uv run python grade.py --run results/chaos-2026-12-23/C01-C03 --run results/chaos-2026-12-23/C04-C06 \
  --run results/chaos-2026-12-23/C07-C09 --run results/chaos-2026-12-23/C10-C12 --out /tmp/grades
```
The output is identical to CI's table, except the cluster column. Scanned before committing: no e-mail address, no
key or token.
