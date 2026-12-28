# ADR 0040 — "Break it yourself": the live lab

- **Status:** Accepted (Harith, 2026-12-28: "Yes, build it", to a service that may change the shop's services on the
  CI test cluster only, with a login, one fault at a time and once per 10 minutes per person)
- **Date:** 2026-12-28
- **Builds on:** [ADR 0018](0018-phase7-foundations.md) (the scenarios and their runner),
  [ADR 0016](0016-publish-without-a-cloud-vm.md) (the public page only replays), [ADR 0022](0022-github-login.md)
  (login), [ADR 0031](0031-plan-and-approval.md) (the gateway checks who may answer)
- **Changes:** a new service and its Kubernetes permissions, one gateway route, one field in the agent's GraphQL

## Context
Phase 12 asks that a visitor breaks the shop on the page and watches OpsPilot find out. The page could only replay
recordings: nothing behind it could start a fault. Letting strangers break something is the risky part, so most of this
decision is about what the service must **not** be able to do.

## Decision
1. **A small service, the Chaos API** (`chaos/opspilot_chaos/live.py` and `api.py`), around the runner the lab has used
   since Phase 7. The fault, its signal and its undo are the same code and the same scenario files.
2. **It runs only on the CI cluster.** The public page has no cluster behind it and says so on every card.
3. **Four rules**, checked by the server, never only by the page:

   | Rule | Who checks it | The answer |
   |---|---|---|
   | Only the 8 scenarios marked `public: true` | the Chaos API | 403, or 404 if there is none |
   | A login, any role | the gateway | 401 |
   | One fault at a time | the Chaos API | 409 |
   | One start per person **and** per address in 10 minutes | the Chaos API | 429 with `Retry-After` |

4. **Its permissions** (`deploy/helm/chaos-api/templates/rbac.yaml`), its own ServiceAccount:

   | May | May not |
   |---|---|
   | change the Deployments of order-, payment- and inventory-service | the gateway, Redis, the databases, Kafka, the agent |
   | create and delete Chaos Mesh's pod, network and CPU faults | delete a pod or a Deployment itself, read Secrets |

   `chaos-api-up.sh` asks Kubernetes 15 such questions after every install. A unit test keeps the list equal to what the
   public scenarios change.
5. **Only the gateway can reach it** (NetworkPolicy). The gateway says who is asking in two headers it always writes
   itself, so a visitor can't send their own.
6. **A fault always goes out again.** Any one of these is enough: somebody's approved rollback; 20 minutes; the pod
   being stopped; and, while no run is going, a look every 30 seconds for anything a scenario could have left behind.
7. **The visitor is taken to the first incident with an alarm since the fault went in.** Not "the first that started
   since": an alarm within 5 minutes of another joins its incident, and in the first benchmark run that happened to 6 of
   12 faults. The agent's GraphQL therefore shows `lastAlertAt`.
8. **OpsPilot is not told.** The page says so, and the agent's tools already hide everything about the lab (ADR 0027).

## The proof
`dashboard/live/break-it.live.ts` plays the whole story in a real browser: locked without a login, broken by a visitor,
taken to the live incident, refused as an approver, approved by an admin on the page, recovered, and refused when
starting again too soon. It runs against a stand-in on every dashboard pull request (about a minute), and against the
real cluster with the model on by hand (`chaos` workflow, "live"). Every ordinary chaos run also installs the service
and breaks something through it, without a browser or a model.

## What to know before relying on it
- **A script plays both people**, logged in as the demo users. It knows the right answer: it approves only the plan that
  fits the scenario and rejects others, like the stand-in of Phase 10. The real GitHub login was proven on 22 December,
  outside a cluster. On the CI cluster it is off: a script can't log in to GitHub, and the gateway there may not call the
  internet. A lab for real people would need its Secret, its settings in the chart and a network rule for github.com.
- **The agent can be wrong.** Then nobody approves, and the lab takes the fault out when its time is up.
- **An approval that comes too late brings the fault back.** The executor restores "the revision before", and once the
  lab has taken its fault out, that is the revision with the fault. The 30-second look then removes it.
- **Never beside `chaos/run.py`:** the same look would take that run's fault out. So the graded runs don't install it.
- **The 10 minutes are counted in memory**, in one pod. A restart forgets them, and also takes out whatever was in.

## Not chosen
- **The page talks to Chaos Mesh or Kubernetes directly:** no place for the four rules, and a token in the browser.
- **The agent or its executor breaks the shop too:** what repairs the shop shouldn't be what breaks it, and it would
  need more permissions.
- **The page starts a GitHub Actions run:** needs a GitHub token on a public page, and about 25 minutes until a cluster is up.
