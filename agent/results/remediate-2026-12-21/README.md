# Fix pull requests from a real incident: C02 and C03, 2026-12-21 (step 10.4c)

Does a diagnosed bug end in a tested fix pull request? The detector raises the alarm, the agent diagnoses and plans
with Gemini, and a stand-in for the admin answers. Then the agent writes the fix, the executor tests it in the
no-network sandbox, and a passing fix becomes a pull request
([ADR 0033](../../../docs/adr/0033-fix-pull-requests.md), addendum 1).

- **Run:** [`chaos` 50834665497](https://github.com/HARITH935/OpsPilot/actions/runs/50834665497)
  (`remediate: true`, `remediate_scenarios: C02 C03`). Two kind clusters, one scenario each; faults at 15:58 (C02) and
  15:55 (C03) UTC.
- **Code:** `main` at `c900e3f` (#144). Model `gemini-3.5-flash-lite` (free tier), temperature 0, a fixed seed.
- **Lab:** 720 s of shopping before each fault; the fault stays in until the agent's verdict (at most 1800 s).
- **The stand-in** (`chaos/opspilot_chaos/remediation.py`) approves a plan only if it is one of the scenario's accepted
  remediations for its root service (C02: RESTART_POD or CODE_FIX_PR on inventory-service; C03: CODE_FIX_PR on
  order-service). It rejects every other plan.
- **The job's token could write** (`contents`, `pull-requests`). It went to the executor, and to the agent's read-only
  tools (Harith's choice, addendum 1).

## The result
| Scenario | The fault | The agent's conclusion | Plans | Fix written | Pull request | Tokens |
|---|---|---|---|---|---|---|
| C02 | inventory's cache leaks 128 KB a product view | inventory-service, **resource_saturation** (0.85–0.90) | SCALE_DEPLOYMENT ×3, all rejected | no | **none** | 400 326 (6 incidents) |
| C03 | the index on orders(status, created_at) dropped | order-service, **transient** (0.85–0.90) | NO_ACTION ×3 | no | **none** | 284 702 (3 incidents) |

**0 of 2: no fix pull request was opened, because no fix was ever planned.** Both misses came at the diagnosis, a
step before the fix. The phase's second acceptance item ("C02/C03 passing fix PR opened") is **missed** and reported,
as the first was (2 of 3, [2026-12-20](../remediate-2026-12-20/README.md)). Graded as in ADR 0027, the diagnoses are
0 of 2 correct. Both had the right service and the wrong category, the same kind of miss as Phase 9's graded runs.

## What happened, scenario by scenario
**C02.** The detector alarmed 73 s after the fault, on inventory-service. The first incident (`d4f20b5e`) ended
escalated with a best guess of "transient" (0.69). As the heap filled, the pod was OOM-killed and restarted every
~4 minutes. Each restart brought new alarms, mostly from order-service and payment-service as their sagas timed out.
Three incidents (`178981d6`, `e3505818`, `f0aa24ca`) concluded "inventory-service pods are OOM-killed due to memory
pressure": **the right service and the right symptom**. But each was categorised as resource_saturation, which the
rules turn into SCALE_DEPLOYMENT. The stand-in rejected all three: more pods each leak in the same way. A leak and
real load look alike in one snapshot. What separates them is the shape over time: a heap that climbs steadily at
constant traffic and drops only at a restart. No look compared the heap with the traffic. A last incident after the
revert (`79ba8149`) blamed probe failures and planned the same scale; it was still waiting when the run ended.

**C03.** The fault is a new revision of order-service (its migration drops the index), so it starts with a rollout.
The detector alarmed 70 s in. All three incidents (`0b4467b2`, `2b52e5fa`, `dea50577`) concluded that the alarm was the
**rollout's start-up**: probe failures and CPU/GC spikes that had healed, "normal latency, all replicas ready" →
NO_ACTION. The slowdown is narrow: only the order list by status, p95 from ~2 ms to ~27 ms (the lab's signal; the
line is 25 ms). The agent's evidence called the latency normal, and the rollout gave a plausible story that hid the
one slow endpoint.

## What this run proves, and what it doesn't
- **The wiring works.** Only the remediate job had a write token. The sandbox's image was built on both clusters, the
  executor was given the token, and the stand-in answered every plan made while the fault was in, through the gateway. The read-only `chaos` job
  and grading were skipped, as designed.
- **The fix path itself was not exercised here.** `app/fixer.py` never ran, so no Gemini call wrote an edit and no
  sandbox Job started from an incident. The sandbox and the pull request are proven on the CI cluster by
  `sandbox-check.sh` (#142), with a known fix, not one the model wrote.
- **One run, one sample per scenario.** Not a rate.
- **Not patched for the test.** Teaching the reasoning prompt about heap shapes or rollouts to pass C02 and C03 would
  be fitting the exam; it belongs with the diagnosis work (Phase 9's misses, Phase 11's memory and runbooks), measured
  on all 12 scenarios.

## Files
Per scenario, as the chaos workflow uploaded them, without the logs (as for the graded runs):
- `CXX.json`: the lab's result, with `remediation` (the plans, the answers, the verdict, `pull_request`);
- `agent/incidents.jsonl`: every incident as it ended, with its timeline;
- `agent-grades/`: graded as in ADR 0027;
- `detector/`: the detector's alerts and status.
