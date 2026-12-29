# C03 tried again, 2026-12-29 (step 10.7c)

C03 (a slow search query in order-service) was missed earlier [the same evening](../remediate-2026-12-29-evening/README.md). Two
mistakes were fixed after that ([ADR 0045](../../../docs/adr/0045-healed-and-back-again.md), addendum 1 and 2), and it was run once more.
The scenario is unchanged. The first result stays a miss.

- **Run:** [`chaos` 52529727241](https://github.com/HARITH935/OpsPilot/actions/runs/52529727241), one kind cluster, code `bd0984b`.
- **Quota:** 12 model calls, 295 482 tokens. Model `gemini-3.5-flash-lite` (free tier).
- **Who approves:** a script, logged in as the demo admin. It says yes only to an accepted remediation on the right service.

## The result: repaired
| UTC | |
|---|---|
| 13:41 | false alarms open the incident, 6.6 min before the fault; looks 1 and 2 say "transient" |
| 13:47:39 | the fault goes in: a new revision of order-service |
| 13:51:44 | look 3: order-service, faulty_release (0.85) → **ROLLBACK_DEPLOYMENT order-service** |
| 13:51:59 | approved, 260 s after the fault |
| 13:52:04 | the executor: back from revision 2 to revision 1 |
| 13:55:20 | "recovered: healthy for 3 min" |
| 13:55:29 | only now the lab takes its fault out |

## What this shows, and what it doesn't
- **Shown:** C03 can be repaired from alarm to healthy shop. One success in five repair runs (2026-12-21, 12-23, 12-25
  and twice on 12-29).
- **Not shown: that tonight's two fixes did it.** The model said "faulty_release" this time, and Phase 10's rule for that already
  plans a rollback. The fixes would have been needed for "transient" or a second look at the same moment; neither happened here.
- **Luck played a part.** Two of the three looks went to false alarms before the fault. A third one would have made it C08's miss.
- **As a diagnosis it is wrong** by the rules of ADR 0027: the kind is "missing_index". The agent saw the new revision, not the query.

## Files
As in [2026-12-21](../remediate-2026-12-21/README.md): `CXX.json`, `agent/`, `agent-grades/`, `detector/`, without the logs.
