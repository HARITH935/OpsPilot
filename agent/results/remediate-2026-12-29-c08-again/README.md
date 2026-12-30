# C08 tried again, 2026-12-29 (step 10.7d)

C08 (inventory-service's pods run short of CPU) was missed earlier [the same evening](../remediate-2026-12-29-evening/README.md): false
alarms had used the incident's three looks. After [ADR 0046](../../../docs/adr/0046-a-new-incident-after-three-healed-looks.md) it was run once
more. The scenario is unchanged.

- **Run:** [`chaos` 52558794181](https://github.com/HARITH935/OpsPilot/actions/runs/52558794181), one kind cluster, code `9ce8b58`.
- **Quota:** 22 model calls, 300 131 tokens. Model `gemini-3.5-flash-lite` (free tier).

## The result: missed, by the test's own stand-in for the admin
| Seconds after the fault | |
|---|---|
| −78 | an alarm on inventory-service opens an incident |
| 0 | the fault goes in (16:29:35 UTC) |
| 85 | the moment the agent's look examines |
| 193 | inventory-service, resource_saturation (0.80) → **SCALE_DEPLOYMENT inventory-service**, waiting for approval |
| 1843 | nobody has answered; the lab takes its fault out |

Service, kind and plan were all three right. The script that stands in for the admin answered only incidents with an alarm **after** the
fault went in, and this one's only alarm was before it. An admin would have seen the plan in the Command Center. The stand-in now also
answers a plan whose look examined a moment after the fault ([ADR 0032](../../../docs/adr/0032-executor-recovery-postmortem.md), addendum 4).

## What this shows, and what it doesn't
- **Shown:** the agent can find C08's cause and the accepted repair, 3 min into the fault.
- **Not shown:** that the scale brings the shop back. It was never carried out. [The next run](../remediate-2026-12-30-c08/README.md) showed that the
  autoscaler had already added the pods, and that the shop met its targets.
- **Not shown: ADR 0046's rule.** Every incident of this run had one look, so none was used up.
- **The official grade is wrong (✗)** and stays: ADR 0027 grades the first incident with an alarm after the fault, and that one said
  "transient" about api-gateway.
- Two later incidents during the fault said "transient" as well. Without the first one, C08 would have been missed by the agent itself.

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the logs.
