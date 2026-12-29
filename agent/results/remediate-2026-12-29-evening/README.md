# Six repairs tried in one evening, 2026-12-29 (step 10.7c)

Does OpsPilot repair these faults on a real cluster with the model on, now that a new revision is undone first
([ADR 0043](../../../docs/adr/0043-repair-first.md)) and C07 always shows ([ADR 0044](../../../docs/adr/0044-a-c07-that-always-shows.md))?
Reported apart from Phase 10's results: the rules and the accepted answers are different ones.

| Run | Scenarios | Code | Model calls | Tokens |
|---|---|---|---|---|
| [`chaos` 52514724249](https://github.com/HARITH935/OpsPilot/actions/runs/52514724249) | C07, C10, C02 | `a0e7768`: ADR 0043 + 0044 | 56 | 1 152 087 |
| [`chaos` 52517022849](https://github.com/HARITH935/OpsPilot/actions/runs/52517022849) | C06, C03, C08 | `247c0c5`: the same + [ADR 0045](../../../docs/adr/0045-healed-and-back-again.md) | 54 | 1 027 673 |

One kind cluster per scenario, each run once. Model `gemini-3.5-flash-lite` (free tier). A script logged in as the demo admin
approves, and only an accepted remediation on the right service.

## The result: 4 of 6
"Approved" and "recovered" are seconds after the fault went in. The lab takes its fault out only after the verdict.

| Scenario | The fault | Plan → the stand-in's answer | Approved | Recovered |
|---|---|---|---|---|
| C07 | inventory's consumer waits 1.5 s a message | SCALE inventory-service → rejected; ROLLBACK inventory-service → **approved** | 251 | **yes**, 581 |
| C10 | api-gateway's key file path is wrong | ROLLBACK api-gateway → **approved** | 596 | **yes**, 806 |
| C02 | inventory-service leaks memory | SCALE inventory-service → rejected; ROLLBACK inventory-service → **approved** | 1192 | **yes**, 1433 |
| C06 | order-service's connection pool is 2 | ROLLBACK order-service → **approved** | 164 | **yes**, 585 |
| C03 | order-service's slow search query | SCALE order-service → rejected; then "no action" | – | **no**, 30 min |
| C08 | inventory-service's pods run short of CPU | none during the fault | – | **no**, 30 min |

## What happened in each
- **C07:** the queue grew to 468 unread messages; at the next reading after the rollback it was 1.
- **C10:** the agent named the setting (`JWT_PUBLIC_KEY_FILE`). It was slow because of false alarms: an incident opened 10 min
  before the fault had used its third look 13 s before it. The fault got a look only when a new incident opened, 9 min in.
- **C02:** three looks in a row said "transient", two of them after seeing pods killed for using too much memory. Then a scale,
  which only spreads a leak.
  **Part of the delay was a bug:** two services alarmed at the same moment, the second look dropped its answers as already
  there, and the rule that looks for a new revision found none. The rollback came one look, 4 min, later. Fixed since (ADR 0045,
  addendum 1); this result is from before the fix.
- **C06:** the agent named the setting (`SPRING_DATASOURCE_HIKARI_MAXIMUMPOOLSIZE`) at the first look during the fault.
- **C03, missed.** Three looks: "transient", "resource_saturation", "transient". The second one should have led to the rollback and
  didn't, by the same bug as in C02 (looks 1 and 2 examined the same moment, 12:35:45 UTC). The third should have, as "healed by
  itself" was said for the second time, but the rule of ADR 0045 counted only the look just before. Both fixed since (ADR 0045,
  addendum 1 and 2); this result is from before.
- **C08, missed.** An incident opened 9 min before the fault by false alarms had used its three looks 6 min, 5 min and 30 s
  before it, each time "transient". The fault's own alarms, 1 and 4 min in, joined that incident and got no look. **Not fixed.** Three looks an
  incident is a safety rule of the project (ADR 0028).

## Which rule made the plan
- **C07 and C02:** ADR 0043. The model said "resource_saturation", for which the plan used to be a scale.
- **C10 and C06:** Phase 10's rule for a wrong setting that came with a revision. ADR 0043 wasn't needed.
- **ADR 0045's rule made none of these plans.** C06 ran with it and didn't need it; C03 needed it and it didn't fire.

## What this shows, and what it doesn't
- **One run each.** It shows that these repairs can happen from alarm to healthy shop, not how often they do.
- **A repair is not a right diagnosis.** By the strict rules of ADR 0027 (service and kind, first incident after the fault)
  **none of the six is correct.** C06 comes closest (the right setting, called "config_error" instead of "misconfigured_pool"),
  and C10's second incident was right, but the graded one is the false alarm's. For C07 the model blamed Redis
  timeouts, for C02 "resource_saturation": the rollback was right without the cause.
- **In this lab a new revision is always guilty.** The rule can't be caught undoing a good release here. That is why a person decides.
- **The person was a script** that knows the right answer. It rejected every plan the scenario doesn't accept, as an admin might not.

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the logs.
