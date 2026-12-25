# The remediate run after step 9.10: C02 and C03, 2026-12-25 (Phase 10's second acceptance item, third try)

Does an incident end in a tested fix pull request, now that the agent sees every metric against before the trouble
([ADR 0039](../../../docs/adr/0039-now-against-before.md)) and C02 is a fair test
([ADR 0033](../../../docs/adr/0033-fix-pull-requests.md) addendum 3)?

- **Run:** [`chaos` 51662158444](https://github.com/HARITH935/OpsPilot/actions/runs/51662158444) (`remediate: true`,
  `remediate_scenarios: C02 C03`), two kind clusters, 2026-12-24 from 20:31 UTC, all jobs green.
- **Code:** `main` at `cad60bc`, from the branch `run/remediate-c02-c03-9.10`. Detector `model-v2`. Model
  `gemini-3.5-flash-lite` (free tier).
- **Quota:** 52 model calls, 981 160 tokens. One call failed (see "A lost answer").
- **Lab:** both faults showed their signal.

## The result: 0 of 2, no pull request
| Scenario | The fault | The agent's conclusion | Plan → the stand-in's answer | Pull request |
|---|---|---|---|---|
| C02 | inventory's cache leaks 128 KB a product view | inventory-service, resource_saturation (0.85): right service, wrong category | SCALE_DEPLOYMENT → rejected | none |
| C03 | the index on orders(status, created_at) dropped | order-service, transient (0.85): right service, wrong category | none ("it healed by itself") | none |

"C02/C03 passing fix PR opened" is **missed a third time: 0 of 2**. The fixer never ran, so this run says nothing about
the fair C02 test of step 10.4d.

## What happened: the facts were there
In earlier runs the deciding fact was often missing from the evidence. Not this time.

**C02.** At the third look (18 min into the fault) the agent had in front of it:
- both inventory-service pods killed for memory (OOMKilled), twice each;
- the service's memory at 1153 MB, before 555 MB (two pods now, one before);
- its traffic the same: 7.78 requests/s, before 7.57.

The category it chose is described to it as kills "that come with more traffic". The traffic had not grown. The
reviewer named the right answer, a memory leak in the code, as the alternative at every look, and still kept the wrong
one at 0.85.

One thing in the evidence did not help: the line of the heap after garbage collection read 68 → 71 → 88 → 129 → 151 →
118 → 173 → 106 → 145 → 115 → 138 → 113 MB. Each kill resets it, so the climb looks like noise, and the line's
"CLIMBING" mark did not appear.

**C03.** At both looks "what changed most" began with the database (first look: 508 189 rows read per second, before
100) and then the list of orders (65.5 ms, before 3.03 ms). The agent cited neither. It concluded that a rollout had
caused "transient startup issues". A fair caveat: "before" fell into the quiet start of the load, so the traffic had
grown too, from 2.5 to 9.9 requests/s. That explains 4 times more rows, not 5000 times.

An alarm about 1.5 minutes before the fault opened this incident, so its first look, 3 minutes later, came 93 s after the fault. The
alarmed signals (CPU, memory, the gateway's latency) read "back to normal" or "recovering" by then, so "transient" stayed
on offer.

## A lost answer
A second C02 incident reached its third look with 160 pieces of evidence. Gemini refused the request ("400: the specified
schema produces a constraint that has too many states") and the incident was escalated without an answer. It is not the
graded incident. Repaired afterwards in [#173](https://github.com/HARITH935/OpsPilot/pull/173) (ADR 0039 addendum 2).

## What this run shows, and what it doesn't
- **A visible fact is not yet a right answer.** Here the model, or the way it is asked, was the limit and not the
  evidence. Two scenarios, one run each: a sign, not a rate.
- **C02 went backwards** against 2026-12-23 (code_bug, correct). One sample each, so no cause can be named.
- **Not patched for the test and not run again.**

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the
logs.
