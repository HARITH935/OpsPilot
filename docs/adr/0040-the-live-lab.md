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
2. **It runs only on the CI cluster.** (Since 2026-12-29 also on a cluster of your own, in a Codespace:
   [ADR 0047](0047-the-lab-in-a-codespace.md).) The public page has no cluster behind it, so since 2027-01-01 it has no
   such button either: one line at the top leads to the proof below. Before, every card had the button switched off with
   the reason beside it, and eight grey buttons looked like a broken page.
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

**On the real cluster, 2026-12-28.** The first try ([52233748209](https://github.com/HARITH935/OpsPilot/actions/runs/52233748209))
stopped at the test's own second login. In the second ([52275274524](https://github.com/HARITH935/OpsPilot/actions/runs/52275274524))
everything worked up to the admin's answer, and OpsPilot noticed 70 seconds after the press. But the fault was a bad
release (C05), which needs a rollback, and the model said "fix the code" in all three incidents. The admin rejected each,
and nobody could approve anything. Two things about the story were changed after that:
- **It starts in a calm shop.** The fault's alarm had joined an incident that some noise after the start had opened, and
  got the last of its three looks, 38 seconds after the fault. `live-check.sh` now waits until nothing has alarmed for 6
  minutes. The graded runs shop for 12 minutes before a fault for the same reason.
- **Its fault is C01**, a setting with a typo, whose cause the agent named in all five runs saved in `evals/results`. The
  story tests the button, the page and the repair. How often the agent is right is the graded runs' question, and what
  happened with C05 stays written down here.

The third try ([52292818806](https://github.com/HARITH935/OpsPilot/actions/runs/52292818806)) went through to its end, on the
page the cluster itself serves ([ADR 0041](0041-the-command-center-on-the-cluster.md)):

| After the press | |
|---|---|
| 0:00 (12:45:41 UTC) | A visitor presses "Break it yourself": payment-service gets a database address with a typo |
| 1:10 | OpsPilot has noticed by itself, and the page takes the visitor to the live incident |
| 4:11 | The agent has named the cause: payment-service, a wrong setting, 90 % sure. The admin approves the rollback on the page. The visitor sees the same plan, with its buttons locked |
| 4:25 | The executor has brought the old revision back |
| 7:41 | The shop has been healthy for 3 minutes: the incident is closed, with its postmortem |
| after 10:00 | The visitor's second start is taken (a killed pod, which heals by itself). One more, right after it, is refused |

![The plan as the admin saw it](../images/live-plan.png)
![The Chaos Lab afterwards: the approved fix repaired the shop](../images/live-over.png)

- **inventory-service alarmed first, payment-service was the cause.** The agent followed the evidence, not the first alarm.
- The first plan was the right one, so nothing was rejected. That is one run of the scenario the agent knows best, and says
  nothing about how often it is right.
- Shoppers were in the shop all the time: over the whole half hour, 33 of their 8,369 requests got a 503.
- The whole run took 12 model calls and 198,744 tokens; this incident 70,053 of them. The rest went into some noise after
  the start, which the agent called "healed by itself".

## What to know before relying on it
- **A script plays both people**, logged in as the demo users. It knows the right answer: it approves only the plan that
  fits the scenario and rejects others, like the stand-in of Phase 10. The real GitHub login was proven on 22 December,
  outside a cluster. On the CI cluster it is off: a script can't log in to GitHub, and the gateway there may not call the
  internet. A lab for real people would need its Secret, its settings in the chart and a network rule for github.com.
- **The agent can be wrong.** Then nobody approves, and the lab takes the fault out when its time is up.
- **It remembers a rejected answer too, and can take it for support.** An incident goes into the agent's memory once its
  plan has been answered ([ADR 0034](0034-incident-memory-and-rag.md)). In the second live run it quoted the memory of its
  own rejected answer as evidence for the same answer, in both incidents that followed. Seen, and not changed here.
- **An approval that comes too late brings the fault back.** The executor restores "the revision before", and once the
  lab has taken its fault out, that is the revision with the fault. The 30-second look then removes it.
- **Never beside `chaos/run.py`:** the same look would take that run's fault out. So the graded runs don't install it.
- **The 10 minutes are counted in memory**, in one pod. A restart forgets them, and also takes out whatever was in.

## Not chosen
- **The page talks to Chaos Mesh or Kubernetes directly:** no place for the four rules, and a token in the browser.
- **The agent or its executor breaks the shop too:** what repairs the shop shouldn't be what breaks it, and it would
  need more permissions.
- **The page starts a GitHub Actions run:** needs a GitHub token on a public page, and about 25 minutes until a cluster is up.
