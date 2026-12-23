# The agent on the 12 chaos scenarios: the fourth graded run, 2026-12-22 (step 9.9b), spoiled by the quota

The agent after step 9.9 ([ADR 0035](../../../docs/adr/0035-still-out-of-normal.md)): "transient" is allowed only
once the alarm's signals are back to normal. Graded by the same rules as runs 1–3
([ADR 0027](../../../docs/adr/0027-grading-the-agent.md)).

**This run does not measure 9.9.** Gemini's free daily quota for the project ran out at **14:00:18 UTC**, 3½ minutes
after the first wave of faults went in. From then on, 33 of the agent's 77 model calls were refused (429 "You
exceeded your current quota", plus a few 503 "high demand"). An incident whose questions are refused ends escalated,
most of them with no answer at all. The quota had been used earlier the same day by another session's two graded
runs (11.3: 162 and 132 calls) and the day's pull request checks. The free limit turned out far below the ~500
requests a day that third-party pages report (ADR 0024).

- **Run:** [`chaos` 51070008904](https://github.com/HARITH935/OpsPilot/actions/runs/51070008904) (`grade: true`, four
  kind clusters in parallel, 3 scenarios each), faults 13:54–14:48 UTC.
- **Code:** main at `28cc8d7` (9.9 merged as #147, plus a docs commit), dispatched from the branch `run/graded-9.9b`
  at that commit. A run queued on main itself was cancelled by a later push to main before it started.
- **Model:** `gemini-3.5-flash-lite` (free tier), temperature 0, a fixed seed. Incident memory on (11.2).
- **The lab failed one scenario:** C07's consumer lag never rose above 20 (it peaked at 11), so its injection counts as
  failed. The other 11 passed. The detector's grade (`model-v1`) is unaffected by the quota: **11 of 12**, median
  70.2 s ([grades/grades.md](grades/grades.md)), its fifth sample.

## What the agent did, as graded
| | Run 1 | Run 2 | Run 3 | **Run 4 (this)** |
|---|---|---|---|---|
| **Correct** | 2 | 3 | 3 | **2 (C01, C10)**; not a valid measure |
| Diagnosed / escalated | 10 / 1 | 8 / 4 | 9 / 2 | 3 / 8 |
| Model calls made / refused | 48 / 5 | 117 / 0 | 137 / 0 | **44 / 33** (429 quota, 503) |
| Every incident | 18, 660 157 tokens | 16, 1 660 638 tokens | 18, 2 025 375 tokens | 16, 892 483 tokens |
| Cited evidence ids found | 115 of 115 | 100 of 100 | 107 of 107 | 85 of 85 |

**Before the quota ran out,** the first wave of faults went in (C01, C04, C07 and C10, 13:54–13:57 UTC):
- C01 and C10 were correct.
- C04 was escalated with a wrong best guess.
- C07's fault never showed (the lab failure above).

The second and third waves (C02, C03, C05, C06, C08, C09, C11, C12) ran with the model refusing. Four scenarios is
too few to say anything about 9.9.

**What still worked:**
- **The signals check.** Signals were judged back to normal 65 times, recovering 21 times and still out of normal 8
  times, on the lab's real Prometheus.
- **Nothing unreviewed became a diagnosis.** A refused review ends escalated.
- **Every cited id was real.**

## What changes because of it
- **One Gemini-heavy run per day.** No other run may use the key that day, the other session's included.
- **Dispatch from a branch at main's head,** never on main itself. Every push to main starts a chaos run, and a newer
  one waiting in the queue cancels an older one that is waiting.
- **9.9 is measured again** in the next graded run, after the quota's daily reset.

## Folders
As in runs 1–3: `C01-C03/` … `C10-C12/` are each cluster's `chaos-results` artifact; `grades/` is the grade job's.
The logs stay out of Git. To grade them again:
```bash
cd agent
uv run python grade.py --run results/chaos-2026-12-22/C01-C03 --run results/chaos-2026-12-22/C04-C06 \
  --run results/chaos-2026-12-22/C07-C09 --run results/chaos-2026-12-22/C10-C12 --out /tmp/grades
```
The output is identical to CI's table, except the cluster column. Scanned before committing: no e-mail address, no
key or token.
