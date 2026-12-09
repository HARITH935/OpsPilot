# Runbooks

One runbook per failure in the chaos catalogue (Part B §B6, C01–C12): what you see, where to look, how to confirm
it, how to fix it, and how to tell it's over. Written for whoever is on call, a person or OpsPilot's agent: Phase 11
embeds these files for retrieval (RAG), and the agent cites them as evidence.

| Runbook | Failure | Usual fix |
|---|---|---|
| [C01](C01.md) | A service crash-loops after a release | roll back |
| [C02](C02.md) | Memory leak: heap climbs until the pod dies | restart now, fix the code |
| [C03](C03.md) | Slow query: a database index is gone | a migration that restores it |
| [C04](C04.md) | Network latency between a service and Kafka | nothing in the app; escalate |
| [C05](C05.md) | A release fails part of its requests | roll back |
| [C06](C06.md) | Database connection pool too small | fix the setting |
| [C07](C07.md) | A Kafka consumer falls behind | more consumers (scale out) |
| [C08](C08.md) | A service is short of CPU | more pods (scale out) |
| [C09](C09.md) | Redis is down | bring Redis back |
| [C10](C10.md) | The gateway crash-loops after a key setting change | roll back |
| [C11](C11.md) | A pod was killed | nothing: Kubernetes replaces it |
| [C12](C12.md) | The payment provider rejects payments | nothing in the app; escalate |

## How they're written
- **The failure as you meet it, not as the chaos lab makes it.** A runbook describes a kind of failure, how to
  recognise it and how to fix it. It never says how the lab causes it (the `CHAOS_*` switches, which setting on
  which Deployment): that, and the graded answer, are in `chaos/scenarios/` (ADR 0018), which the agent must not
  read. Otherwise the benchmark (Phase 13) would measure lookup, not diagnosis. "Compare the env of the last two
  revisions" is a runbook step; "it's setting X" is not. Real settings appear where they are the fix (C06's pool
  size), as in any runbook.
- **The same sections everywhere** (What you see · Where to look · Confirm it · Likely causes · Fix · Check it's
  over · Don't), so a search returns comparable pieces.
- **Real names only:** every panel is one on the dashboards in `deploy/helm/monitoring/dashboards/` (Grafana folder
  "General", tag `opspilot`), every query runs on our Prometheus or Loki, every command on our cluster.
- **Several runbooks can fit one incident.** A slow order list (C03) and a starved pool (C06) look alike at first:
  the "Confirm it" steps tell them apart.

## Commands used throughout
```bash
kubectl get pods -n opspilot-apps                                        # restarts, CrashLoopBackOff, age
kubectl rollout history deployment/<name> -n opspilot-apps               # the revisions; the newest is last
kubectl rollout history deployment/<name> -n opspilot-apps --revision=N  # one revision's pod template, env included
kubectl rollout undo deployment/<name> -n opspilot-apps                  # back to the previous revision
kubectl logs deployment/<name> -n opspilot-apps --previous               # the crashed container's last words
kubectl get events -n opspilot-apps --sort-by=.lastTimestamp             # what Kubernetes did, newest last
kubectl get hpa -n opspilot-apps                                         # autoscalers: pods now, CPU vs target
```
Loki: `{service_name="<service>"}` selects one service's logs; add `|= "text"` to filter.
