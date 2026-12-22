# The runbook search on recorded evidence (step 11.2, 2026-12-21)

`uv run python memory_eval.py --model <bge-base-en-v1.5 folder> --run results/chaos-2026-12-16 --run results/chaos-2026-12-17 --run results/chaos-2026-12-18`
([`retrieval.md`](retrieval.md) is its output.) For each scenario of the three graded runs (9.6, 9.7, 9.8) the evidence the
specialists had collected is turned into one query (`query_of`: what alarmed + each piece of evidence's one-line summary,
the rule fixed before this was run) and the 84 runbook sections are searched. A hit is the scenario's own runbook (C05's
for C05). **Nothing was tuned on these numbers.**

| | queries | top-1 | top-3 (what the model is shown) |
|---|---|---|---|
| **BAAI/bge-base-en-v1.5** | 34 | **11 (32 %)** | **16 (47 %)** |
| the fake embedder (hashed words: the floor) | 34 | 7 (21 %) | 12 (35 %) |

Per run, real model: top-1 36 / 25 / 36 %, top-3 55 / 50 / 36 % (runs 1, 2, 3).

## What it says, and what it doesn't
- The model beats counting words, but **half of the time the right runbook is not among the three shown.** The memory is
  background, not an oracle, and the prompt says so (`MEMORY_NOTE`); code also refuses a hypothesis that rests on
  memory alone.
- The nearest section is always 0.26–0.34 away, right or wrong: **no distance cutoff separates good hits from bad ones**
  on this data (the cutoff of 0.6 only guards against text with nothing in common).
- Several misses are near-misses in meaning: C02 (a leak) finds C08's (CPU/memory saturation); C01 finds C04's. A
  stricter "same family" reading would score higher; it was not used, to avoid grading myself generously.
- The queries are the *agent's* evidence from Phases 9's graded runs, which had their own faults (it found the right
  root service in 7–10 of 12). A better query (only the abnormal evidence; the alert's signals weighted) is the obvious
  next experiment: **not run**, because it would be tuned on these same 34 answers; it needs fresh recordings.
- 12 scenarios × 3 runs are 34 samples from one agent: a rough size, not a rate.
