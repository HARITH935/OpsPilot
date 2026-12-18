# ADR 0028 — After the first graded run: a second look, a reviewer that must check, errors before and now

- **Status:** Accepted (Harith, 2026-12-16: "b" = general fixes and a second graded run; then "25 per look, ≤ 3 looks",
  "Alternative + one probe", "Yes, before vs now")
- **Date:** 2026-12-16
- **Builds on:** [ADR 0027](0027-grading-the-agent.md) and its addendum 1 (the first graded run: 2 of 12),
  [ADR 0024](0024-phase9-foundations.md) (evidence by code, the LLM to reason)
- **Changes:** Part B §B5.2 (when the graph investigates again, when it probes) and CLAUDE.md §9 (the step limit)

## Context
The first graded run scored the agent 2 of 12 against a target of 8. Read after grading, the misses grouped into
causes that are not about any one scenario:
1. **The categories overlapped.** "A newly deployed version misbehaves" (`faulty_release`) also took in a wrong
   setting a rollout brought, which Part B's own catalogue calls `config_error`. Twice the statement named the cause
   and the label didn't.
2. **One look, early.** An incident was investigated at its first alert and again only for a new service. A fault
   that builds (a leak, latency) looked healed a minute in, and later alarms changed nothing.
3. **The evidence window was mostly the time before the fault.** Logs and traces covered the 15 minutes up to an
   alert that comes 1–2 minutes into a fault, so normal background errors (optimistic-lock conflicts under load) read
   like the cause. Four graded incidents had been opened by false alarms just before the fault and kept that story.
4. **The reviewer always agreed** (22 of 22 at 0.85 or 0.90), so the probe meant for doubt never ran.
5. **A busy free tier:** 5 of 48 calls failed with 503 after 3 attempts within ~7 s.
6. **25 steps per incident** left a third look unable to reason.

## Decision
1. **Looks.** An incident gets a new look (dependency analysis, the five specialists, the reasoning) on its first
   alert, on an alert from a service no look has seen, and when the alarms go on: an alert whose window ends 5 minutes
   or more after the moment the last look examined, so its "last 5 minutes" no longer overlap. At most **3 looks**. A
   later look is told what the earlier ones concluded ("an earlier conclusion is a hypothesis like any other; alarms
   that continue contradict transient"), reads their evidence as one-line summaries (still citable) and its own in
   full. The incident ends where its newest look left it. Event time decides, not the clock, so a replay decides the
   same.
2. **25 steps and 3 probes per look**, not per incident (CLAUDE.md §9 changes accordingly): at most 75 steps. The cost
   stays capped by the incident's token budget (200 000, unchanged: ~50 000 a look is the estimate) and the day's.
3. **Before and now.** Logs (Loki's error patterns) and traces (Jaeger's failing traces, up to 20) are asked for the
   last 5 minutes before the alert's moment and for the 15 minutes before those. Each line says "new" or "×N in the 15
   min before"; both answers are evidence. A rule tells the model that an error already there before at a similar
   rate is background, not the cause.
4. **The reviewer must name the strongest alternative** (another service or category that fits the same evidence),
   and may call a hypothesis supported only if the evidence rules the alternative out. Its next check is the query
   that tells the two apart. **Every look probes once before it concludes**, however sure the review: the model picks
   the tool call, code runs it, the reviewer looks again. A failed review gets this second chance too. After that, as
   before: more probes only below 0.7, at most 3.
5. **Categories by what is wrong**, as Part B's catalogue does: a value (`config_error`, "whether a rollout brought
   it or not"), a new version's code (`faulty_release`, "no wrong setting explains it"), code already running
   (`code_bug`), or a dependency; the more specific when two fit (a pool set too small is `misconfigured_pool`).
6. **Gemini's retries:** 5 attempts, waiting about 5, 10, 20 and 40 s (the SDK doubles the wait, plus up to 1 s
   jitter).
7. The recordings that tests replay (9.3's tool answers, 9.5's cassette) were made before these questions and can't
   answer them. Until a new recording replaces them, the three replay tests are marked as expected failures (strict,
   so a stale one that passed would fail). CI records only with the model on since 9.5, so **the path without the
   model is now tested on the cassette**: replayed without its model, the fixed queries must gather CI's evidence,
   and the model's probes are made by hand so every recorded answer is still accounted for. 9.3's recording stays
   (the round-trip tests, the dashboard's recorded health), no longer as the test of that path (ADR 0024 addendum 4
   said it would be).
   **Found by the first re-recording (run 49971249568):** the whole new investigation replayed to CI's incident
   except one second. The recorder stamped each exchange when its answer came back, while a replayed tool's clock is
   that stamp and the tool reads its clock *before* asking: GitHub answered across a second boundary, so
   `recent_commits`' printed "since" moved by 1 s and the first prompt was "not recorded". With the stamp moved back
   to the request in a scratch copy, everything matched (4 model answers, every tool answer). Fix: the recorder
   stamps when the request is sent. That recording is not committed with an edited time; the next k8s run records
   again with the fixed recorder. It did (run 49975348457): that recording is now the cassette `pod-kills-healed` and replays
   exactly, with and without the model; the expected failures are gone.

## Consequences
- **The second graded run is weaker proof than the first.** These fixes were designed after seeing run 1's answers,
  and run 2 uses the same 12 scenarios. Each fix is a general rule, true for any incident (none names a scenario, a
  service or a setting), but a better score could still partly be fitting to these 12. Both runs are reported side by
  side, run 1 as the baseline; a fresh set of faults would be the clean test, and that isn't built.
- The category clarification follows Part B's taxonomy. It probably makes C12's known confound (ADR 0027: the
  simulated provider's failure rate is a visible setting) read as `config_error`; that stays a reported confound.
- **More model calls.** A look now asks at least 4 questions (hypotheses, review, probe, review) instead of 2, and an
  incident may have 3 looks: a graded run might ask ~3× run 1's 48. Whether that fits the free tier's requests per day
  and per minute is checked against AI Studio's numbers before the run; four clusters ask at once, so more 429/503
  answers are likely, which the retries are for. Harith's yes is asked again before the run.
- A second look can also make a right answer wrong (the newest look decides). That is the honest cost of looking again.
- Each look adds ~6 tool calls (Loki and Jaeger twice per target): seconds, no quota.
- The k8s workflow's one real investigation now also runs a real probe, so every CI run proves that path on Gemini.

## Addendum 1 (2026-12-17): the second graded run, 3 of 12
`chaos` [50031850023](https://github.com/HARITH935/OpsPilot/actions/runs/50031850023) on `2e8cad7` (Harith: "ok").
Results: [agent/results/chaos-2026-12-17/](../../agent/results/chaos-2026-12-17/README.md), beside run 1.
- **3 of 12 correct (C01, C09, C10); target ≥ 8 missed.** Run 1: 2 of 12.
- The right service: 10 of 12 (7). The detector: 12 of 12.
- The run: 117 model calls, 1.66 M tokens, 32 probes; no call failed.
- Read after grading, the grades left as graded:
  - **The per-incident token budget (200 000, ADR 0024 addendum 3) took two right answers.** C05 and C06 had
    reached the right service and category at 0.90 and 0.80. A later look's last review would have crossed the
    budget, so it was refused, and the incident escalated at 0.69 with the right best guess (C02 too, with a wrong
    one). This decision raised the calls per incident without raising that budget.
  - The reviewer doubted 3 times in 62 reviews (run 1: 0 in 22); every look probed. C01 now reads `config_error`
    (right); C12 reads `config_error` (the confound predicted above).
  - Alarms before the fault opened 5 of the graded incidents, and their incidents kept explaining warm-up noise:
    still the largest loss, and not addressed here.
  - #120's commit title ("… the chaos scenarios …") reached the agent through `recent_commits` in 4 incidents,
    because it merged as the run began. It names no fault.
- Phase 9's acceptance (≥ 8 of 12) is missed twice and reported. Whether to close Phase 9 or change more is Harith's
  decision.
