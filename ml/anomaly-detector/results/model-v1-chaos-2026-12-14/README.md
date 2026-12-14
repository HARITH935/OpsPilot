# `model-v1` on the 12 chaos scenarios — the graded run of 2026-12-14 (step 8.5)

The anomaly detector (`model-v1`, the GitHub Release) and the three SLO alert rules, side by side on C01–C12, graded by
the rules [ADR 0023](../../../../docs/adr/0023-grading-the-detector.md) fixed before this run.

- **Run:** [`chaos` 49250332712](https://github.com/HARITH935/OpsPilot/actions/runs/49250332712) (`grade: true`,
  four kind clusters in parallel, 3 scenarios each; 2026-12-14 09:04–10:20 UTC), all jobs green
- **Code:** branch `feat/8.5-grading` at `8b69ca6` (the runner flags, `grade.py`); the image of `model-v1`, sha256 `8a78d188…`
- **Lab:** 720 s of shopping before each fault, each fault held ≥ 420 s once its signal showed, all 12 scenarios passed

## The result
| | Model (LSTM autoencoders) | SLO rules (p95 latency, 5xx rate, saga time; `for: 5m`) |
|---|---|---|
| Detected | **11 of 12** (target ≥ 10: met) | 2 of 12 |
| Median time to detect | **64.1 s** | 497.5 s |
| First alarm on the root-cause service | 7 of 11 | 1 of 11 |
| An alarm in the 5 min before a fault | 3 (all on cluster C07–C09) | 0 |

Per scenario: [grades/grades.md](grades/grades.md) (also on the run's summary page), the numbers in
[grades/grades.json](grades/grades.json).

## What the table does not say (looked at after grading; the grades themselves are left as graded)
1. **The model's quiet time was quiet, with one exception.** It could score in the last 2 min of each warm-up, 24 min in
   all: 3 alarms, all on the C07–C09 cluster, all on inventory-service with `pods_ready` the top signal, each 10 min
   45 s–10 min 56 s into a warm-up, which is the first moment it can score at all. The other three clusters: none. The
   cause isn't known: load doesn't explain it (C08 and C09 ran 5 shoppers, like six quiet scenarios elsewhere), and the
   cluster's pod history wasn't saved.
2. **C07 is detected, but not by its first in-window alarm.** That one (inventory-service, `pods_ready`, 15 s after the
   fault) is the warm-up pattern above repeating: 15 s is too soon for the fault to cause 3 breaches in a row. The next
   alarm (order-service, `saga_p95_s`, 105 s) does follow from a slow inventory consumer, so C07 stays detected, but its
   "right service" is luck.
3. **C08 is missed, and why can't be told from this run.** Inventory's alarm switched on 65 s before the fault; an
   alarm that stays on sends no new event, and only the final alarm state was saved, not its history.
4. **C11's "wrong service" is a tie.** api-gateway and order-service (the root) alarmed in the same poll (09:47:47),
   4 ms apart.
5. **The model also sees rollouts.** Every fault set by an environment variable starts a new pod, and several first
   alarms lead with a fresh JVM's signals (`cpu_cores`, `memory_bytes`, `pods_ready`, `restarts`). That is the fault
   for C01, C05, C10 (a bad deploy), but it means an ordinary deploy would probably alarm too: training never saw one.
6. **The rules' C07 detection names no service** (`SagaSlowerThanSLO` is shop-wide) and came 641 s in.

## Folders
`C01-C03/` … `C10-C12/` are each cluster's `chaos-results` artifact: the runner's `Cxx.json` (times, signal values),
and `detector/` (the events read back from `opspilot.incidents`, the rules' `ALERTS` history, the detector's final
`/status` and `/metrics`, its log). Grade them again (the same table, checked):
```bash
cd ml/anomaly-detector
uv run python grade.py --run results/model-v1-chaos-2026-12-14/C01-C03 --run results/model-v1-chaos-2026-12-14/C04-C06 \
  --run results/model-v1-chaos-2026-12-14/C07-C09 --run results/model-v1-chaos-2026-12-14/C10-C12 --out /tmp/grades
```
