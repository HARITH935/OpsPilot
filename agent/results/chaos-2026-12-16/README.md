# The agent on the 12 chaos scenarios — the graded run of 2026-12-16 (step 9.6)

The agent (Phase 9: evidence by code, Gemini to form and review hypotheses) investigating what the anomaly detector
raised during C01–C12, graded by the rules [ADR 0027](../../../docs/adr/0027-grading-the-agent.md) fixed before this
run. The same run graded the detector a second time (ADR 0023's rules).

- **Run:** [`chaos` 49806040930](https://github.com/HARITH935/OpsPilot/actions/runs/49806040930) (`grade: true`, four
  kind clusters in parallel, 3 scenarios each; 2026-12-16 13:19–14:36 UTC), all jobs green
- **Code:** branch `feat/9.6-grading-the-agent` at `dba6cb7`; model `gemini-3.5-flash-lite` (free tier), temperature 0,
  a fixed seed; the lab's switches hidden from the agent's tools
- **Lab:** 720 s of shopping before each fault, each fault held ≥ 420 s once its signal showed, all 12 scenarios passed

## The result
| | |
|---|---|
| **Correct** (diagnosed, the ground truth's service **and** category, every cited id in the evidence) | **2 of 12** (C05, C10) — target ≥ 8: **missed** |
| The detector alerted | 11 of 12 (C08 missed, as in 8.5) |
| The right root service (conclusion or best guess) | 7 of 12 |
| Diagnosed / escalated | 10 / 1 (C11: Gemini answered 503 "high demand") |
| Graded incidents opened by an alarm before the fault | 4 (C03, C06, C07, C09) |
| Cited evidence ids found in the evidence | 115 of 115 |
| Fault → conclusion (the graded incident's last) | 40–636 s, median 94.7 s |
| Every incident of the run | 18 (1 a false alarm), 48 model calls, 660 157 tokens, 0 probes |

Per scenario: [grades/agent-grades.md](grades/agent-grades.md) (also on the run's summary page), the numbers in
[grades/agent-grades.json](grades/agent-grades.json). The detector's second sample:
[grades/grades.md](grades/grades.md): 11 of 12 detected again (median 73.1 s), first alarm on the root cause 6 of 11,
5 alarms in the 5 min before a fault (8.5: 3).

## What the table does not say (looked at after grading; the grades are left as graded)
1. **The answer key stayed hidden.** No evidence item of any incident contains `chaos` or `injected fault`. Real
   settings did show, as decided: the bad database URL (C01), the JWT key path (C10), `PAYMENT_FAILURE_RATE` (C12).
2. **Two misses are the label, not the reasoning.** C01's statement: "a newly deployed revision of payment-service
   introduced a configuration error with an incorrect database URL (postgres-rw-typo)", filed as `faulty_release`.
   C12's: "a newly deployed revision configured PAYMENT_FAILURE_RATE to 0.5", also `faulty_release`. The category
   meanings overlap: a setting changed by a rollout *is* a new release. C12 is the confound ADR 0027 named before the
   run. The C01 fault's second incident (opened at its revert) did say `config_error`, and the C10 fault's second
   said `faulty_release`: the same model draws the line differently each time.
3. **The agent looks once, early.** It investigates at the first alert (61–127 s after the fault here) and again only
   when an alert from a service it hasn't looked at arrives. Faults that build up looked healed at that moment: C02
   (a memory leak, 66 s in): "a transient startup … the service is fully healthy"; C04 (network latency): "transient
   startup issues … self-healed".
4. **False alarms before the fault took four faults.** The detector alarmed in the last minutes of four warm-ups (its
   first moment to score, as in 8.5). Each opened an incident; the fault's alerts joined it within the 5-minute rule,
   and the conclusion stayed with what the false alarm had pointed at: C03, C06, C07 inventory-service's "optimistic
   locking failures" (normal under the lab's load), C09 Redis (right) but transient. C06's fault then raised a second
   incident that read the real cause, "maximum pool size set to 2" on order-service, but its review got a 503 and it
   escalated: not the graded one.
5. **The reviewer never doubted.** In all 22 reviews Gemini answered, the leading hypothesis came back at 0.85 or 0.90,
   right or wrong (two second hypotheses lower: 0.75, 0.30), so no round ended below 0.7 and no probe ever ran: 0 in
   18 incidents. The sceptical instructions of 9.4 didn't make it sceptical.
6. **Where it worked:** C05 (a faulty release: "throwing unhandled exceptions … 5xx errors") and C10 ("set
   JWT_PUBLIC_KEY_FILE to an incorrect path … continuous pod restarts"): the cause sits in a visible change and the
   symptom is loud. C09 named Redis, which is in no trace, from the pods and the errors.
7. **What failed safely:** four reviews Gemini couldn't answer (503) capped the confidence below 0.7, and each of those
   rounds escalated at 0.69. Nothing unreviewed became a diagnosis: the three of those incidents that ended `diagnosed`
   (`51161e68`, `090fda92`, `f156e666`) got there in a later round whose review went through; `14327098` stayed
   escalated. Cost was small: 48 calls and 660k tokens for the whole run, no budget refused.
8. **The 25 steps are per incident, not per round.** `51161e68` (C03) ran three rounds; the third gathered 77 pieces
   of evidence with too few steps left to reason over them (33 used: triage and gathering keep counting), so it kept
   round two's reviewed conclusion. The guardrail did its job; a long incident just stops thinking about new evidence.

## Folders
`C01-C03/` … `C10-C12/` are each cluster's `chaos-results` artifact: the runner's `Cxx.json` (times, the ground truth),
`detector/` (the events read back from `opspilot.incidents`, the SLO rules' `ALERTS`, the detector's status and log),
`agent/` (every incident's final state as `GET /api/incidents/{id}` answers it, the agent's `/status`, `/metrics` and
log) and `agent-grades/` (that cluster alone). `grades/` is the grade job's artifact (both tables). Grade them again:
```bash
cd agent
uv run python grade.py --run results/chaos-2026-12-16/C01-C03 --run results/chaos-2026-12-16/C04-C06 \
  --run results/chaos-2026-12-16/C07-C09 --run results/chaos-2026-12-16/C10-C12 --out /tmp/grades
```
Identical to CI's table, except the cluster column (the artifact folders were called `chaos-results-C01-C03`, …)
and the rules' number in the table's last line: they were ADR 0026 at the time of the run and are ADR 0027 since
step 12.2b's ADR took 0026 first. The tables here are kept exactly as CI made them, so they still say 0026.
Scanned before committing: no e-mail address, no key or token.
