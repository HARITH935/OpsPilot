# Phase 10's acceptance run: C01, C05, C07 after an approval, 2026-12-20 (step 10.6)

Does the shop return to healthy once an admin approves the agent's plan? The detector raises the alarm, the agent
diagnoses and plans with Gemini, a stand-in for the admin answers through the front door, the executor acts, the
recovery check gives the verdict ([ADR 0032](../../../docs/adr/0032-executor-recovery-postmortem.md) addenda 2 and 3).

- **Run:** [`chaos` 50613315292](https://github.com/HARITH935/OpsPilot/actions/runs/50613315292) (`remediate: true`,
  three kind clusters, one scenario each). C01 and C05: attempt 1, faults from 10:49 UTC. C07: attempt 2 (see below).
- **Code:** `main` at `c2e037c` (#138), on branch `run/10.6-acceptance` so the run didn't queue behind main's own.
  Model `gemini-3.5-flash-lite` (free tier), temperature 0, a fixed seed.
- **Lab:** 720 s of shopping before each fault; the fault stays in until the agent's verdict (at most 1800 s).
- **The stand-in** (`chaos/opspilot_chaos/remediation.py`) logs in as the demo admin and approves a plan only if it is
  one of the scenario's accepted remediations for its root service; it rejects every other plan. It knows the ground
  truth, so this run tests the agent's plan and the executor, not a person's judgement.

## The result
| Scenario | The fault | Plan approved | Fault → approval | The verdict | Fault → verdict | Tokens |
|---|---|---|---|---|---|---|
| C01 | payment's `DB_URL` broken (crash loop) | ROLLBACK_DEPLOYMENT payment-service | 80 s | **recovered** | 290 s | 48 506 |
| C05 | order returns 500 on 30 % | ROLLBACK_DEPLOYMENT order-service | 420 s | **recovered** | 751 s | 279 162 (two incidents) |
| C07 | inventory's consumer sleeps 500 ms a message | none (CODE_FIX_PR inventory-service rejected) | - | **no verdict** (fault taken out after 1800 s) | - | 371 925 (two incidents) |

**2 of 3: C01 and C05 healthy again after an approval; C07 not, because the agent never proposed the scale.** The
phase's acceptance (C01, C05, C07) is **missed** and reported, as Phase 9's was.

## What happened, scenario by scenario
**C01.** The detector alarmed 68 s after the fault; the agent concluded "payment-service, config_error (0.90)" in
11 s and planned a rollback (risk high); the stand-in approved it 1 s later; the executor rolled payment-service back
from revision 2 to 1 (one environment variable differs); healthy for 3 minutes → `resolved` at 10:53:47. One look,
four model calls, 48 506 tokens.

**C05.** Two incidents: an alarm joins an incident when it comes within 5 minutes of that incident's last one, and
the alarm at 10:55:32.138 came 5 minutes and 4 ms after the first incident's last (10:50:32.134).
1. `7a841ce4` (10:50:17): "order-service, **code_bug** (0.85)" → CODE_FIX_PR. The stand-in **rejected** it: the
   ground truth is a faulty release, and a fix PR doesn't take a bad release out. Wrong category; graded ✗
   ([agent-grades](C05/agent-grades/agent-grades.md), ADR 0027 grades the incident holding the first alert).
2. `1e2e8c1f` (10:55:32): "order-service, **faulty_release** (0.85)": its changes agent saw revision 2 begin right
   at the fault. Rollback approved 16 s after the plan; executed; healthy for 3 minutes → `resolved` at 11:01:16.
3. **Then the echo** (the first of the three fixes in addendum 3): at 11:03:47 the detector alarmed again with a
   window of 10:53:45–11:03:30, which still held the fault. That started a second look (66 317 tokens) that
   reached the same rollback ("plan unchanged, already approved") and left the incident `diagnosed` instead of
   `resolved`. Now such an alarm only joins the incident, and a look that reaches an executed plan again hands it
   to a human (`escalated`).

**C07** (attempt 2; attempt 1 had no agent, see addendum 3's third fix). The incident opened **before the fault**:
during the 12 minutes of shopping, payment-service alarmed on its start-up (14:46:32) and inventory-service as its
autoscaler added a pod (14:47:47). The fault went in at 14:48:52 and its first alarms (14:49:17, 14:50:17) joined
that incident, within 5 minutes of its last one.
1. `985ff63e`: looks 2 and 3 concluded "inventory-service, **code_bug** (0.90)", from
   failing traces with `ObjectOptimisticLockingFailureException`, which its own evidence marked "also before" (4 in
   the 15 min before the fault; a stock reservation retries such a conflict by design, step 1.6) → CODE_FIX_PR.
   The right service, the wrong category; graded ✗. By 14:50:30, 98 s into the fault, it had used all 3 looks. The
   stand-in **rejected** the plan at 14:54:07 (it answers once the fault's signal shows; C07's lag passed 20 messages
   at 285 s). A rejected plan goes to a human; the agent doesn't plan again.
2. The lag then grew from ~20 to 1916 messages, but the detector's next alarms (15:10:45 on) named
   **payment-service** (memory, CPU, provider calls), not inventory. A new incident, `f861049f`, looked three times
   at payment-service and concluded "transient" each time → NO_ACTION.
3. At 1800 s there was no verdict, and the runner took the fault out as always; the shop recovered by itself.

So C07 failed on the diagnosis, not on the remediation: SCALE_DEPLOYMENT was never planned, so the executor's scale
was never tried here (it is proven on the cluster by `executor-check.sh`).

## What this run proves, and what it doesn't
- The whole loop works on a real cluster: detector → agent → plan → an ADMIN's answer through the gateway → the
  executor's scoped Kubernetes write → the recovery check → postmortem.
- **One run, one sample per scenario.** Not a rate; Phase 13 runs each scenario 5 times.
- The stand-in knows the answer. A wrong plan is rejected, not tried, so a wrong diagnosis costs time here, not damage.
- C05's first diagnosis was wrong, and it is graded so; the shop recovered from the second incident's plan.
- Graded as in ADR 0027, the three diagnoses are 1 of 3 correct (C01); C05 and C07 had the right service and the wrong
  category, the same kind of miss as the graded runs.
- An incident opened by an alarm before a fault can use up its looks before the fault shows (C07); the graded runs
  saw such early incidents too (`incidents opened by an alarm before the fault` in the grades).

## Files
Per scenario, as the chaos workflow uploaded them (without the logs, like the graded runs): `CXX.json` (the lab's
result, with `remediation`: the plan, the answers, the verdict), `agent/incidents.jsonl` (every incident as it ended,
with its timeline and postmortem), `agent-grades/` (graded as in ADR 0027), `detector/` (its alerts and status).
