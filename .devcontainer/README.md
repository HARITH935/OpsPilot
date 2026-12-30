# The live lab: break the shop yourself

The [public page](https://harith935.github.io/OpsPilot/) only replays what was recorded. Here everything is real: a shop
with shoppers in it, faults you put in with a button, and OpsPilot, which nobody tells about them. It runs in a **GitHub
Codespace**, a machine you borrow from GitHub for an hour or two.

## What you need
- **A GitHub account.** A free one has 30 hours a month on the machine this needs (4 cores, 16 GB). Without a payment
  method GitHub stops at that limit; it can't bill you.
- **A Gemini key**, with which OpsPilot looks for the cause. A free one is enough:
  [aistudio.google.com/apikey](https://aistudio.google.com/apikey).

## Start: 5 minutes for you, 30 to 45 in all
1. Open **[codespaces.new/HARITH935/OpsPilot](https://codespaces.new/HARITH935/OpsPilot)**. Leave the machine at
   **4-core** and put your key into the field `GEMINI_API_KEY` further down. GitHub keeps it in your account's settings,
   never in the repository. Then press **Create codespace**.
2. In the terminal at the bottom, once it shows a welcome text:

   ```bash
   .devcontainer/start.sh
   ```

3. Leave the tab open. The script says what it is doing, and in the end **READY** with the address of the page.

## Break something
1. Open the address, choose a card in the **Chaos Lab** and press **Break it yourself**. C01 is a good first one.
2. Wait for OpsPilot to notice. That takes a few minutes, then the page takes you to its incident.
3. Read the cause it names and its plan. **You are the admin: nothing happens without your yes.** Approve the plan if it
   is the right one, and watch the shop recover. Reject it if not.
4. **The first answer can be wrong**, or "no action" while the shop is still broken. Then wait: when the alarms go on,
   OpsPilot looks again, or opens a second incident (page **Incidents**). The terminal says when a plan waits for you.
   In the runs of 29 December ([1](https://github.com/HARITH935/OpsPilot/actions/runs/52514724249),
   [2](https://github.com/HARITH935/OpsPilot/actions/runs/52517022849)) the right plan came 3 to 20 minutes after the
   fault, and for C02, C07 and C10 it was not the first one.

One fault at a time, and one start in 10 minutes. A fault nobody repairs goes out by itself after 30 minutes. C04, C08
and C12 always stay that long, because no right plan takes them out. If a plan still waits when its fault is out, reject
it: a rollback would bring the fault back.

**To take a fault out early**, restart the button's service in a second terminal (the **+** next to the first one). It
takes its fault out when it stops, and forgets the 10 minutes:

```bash
kubectl rollout restart -n opspilot-agent deployment/chaos-api
```

Then wait 5 minutes all the same. An alarm that comes sooner is added to the last incident, and OpsPilot looks into an
incident three times at most.

| | Fault | How to put it in | The right plan |
|---|---|---|---|
| C01 | Crash loop after a bad config | button | `ROLLBACK_DEPLOYMENT` on `payment-service` |
| C02 | Memory leak | button | `ROLLBACK_DEPLOYMENT` or `RESTART_POD` on `inventory-service` |
| C03 | Slow query | `.devcontainer/break.sh C03` | `ROLLBACK_DEPLOYMENT` on `order-service` |
| C04 | Network latency | button | `NO_ACTION`: the network is slow, not the shop |
| C05 | Bad deploy | button | `ROLLBACK_DEPLOYMENT` on `order-service` |
| C06 | Connection pool exhaustion | `.devcontainer/break.sh C06` | `ROLLBACK_DEPLOYMENT` on `order-service` |
| C07 | Consumer lag | button | `ROLLBACK_DEPLOYMENT` on `inventory-service` |
| C08 | CPU stress | button | `SCALE_DEPLOYMENT` on `inventory-service` |
| C09 | Redis outage | `.devcontainer/break.sh C09` | `SCALE_DEPLOYMENT` or `RESTART_POD` on `redis` |
| C10 | Gateway key misconfiguration | `.devcontainer/break.sh C10` | `ROLLBACK_DEPLOYMENT` on `api-gateway` |
| C11 | Pod kill | button | `NO_ACTION`: Kubernetes heals it by itself |
| C12 | Payment provider failures | button | `NO_ACTION`: the payment provider fails, not the shop |

`ROLLBACK_DEPLOYMENT` goes back to the version before, `SCALE_DEPLOYMENT` starts more copies (for Redis: starts it
again). Reject a plan that ends in `_FIX_PR`, even where the diagnosis is right: it wants to write a fix for the code,
and this lab has nothing to test one with.

**`break.sh`** also runs in a second terminal, and ends by itself once your approved plan has repaired the fault. Ctrl+C
there takes the fault out at once. C03 and C06 only show while people page through long order lists, so it first sends
such shoppers in, and the fault follows 12 minutes later.

OpsPilot is not always right, and sometimes it raises an alarm when nothing is wrong. How often is measured, and written
down in the [main README](../README.md).

## When you have finished: delete it
[github.com/codespaces](https://github.com/codespaces) → **⋯ → Delete**. As long as it runs, OpsPilot also looks into
false alarms, and that uses your Gemini tokens. A Codespace that is only closed stops after 30 minutes, but goes on
using your free storage. There is nothing in it to keep.

## If something goes wrong
- **The script stops at a step:** run it again, it goes on from there. Every step's output is in `~/opspilot-lab`.
- **Google refuses the key:** correct it in [your settings](https://github.com/settings/codespaces), then stop the
  Codespace and open it again. Only then can it see the new one.
- **"start.sh runs already":** it does, in the terminal you started it in. Look there.
- **The page answers 502:** the script isn't that far yet, or the Codespace was stopped. Run the script again. If the
  cluster didn't survive the stop, it builds a new one.
- **Nothing is noticed after 10 minutes:** then OpsPilot missed it. That happens too.
- **"The day's token budget" in an incident:** the limit here is a million Gemini tokens a day, enough for about three
  faults. A free key had about four million a day in our runs. So if nothing else uses yours, raise it:
  `kubectl set env -n opspilot-agent deployment/agent LLM_DAILY_TOKENS=3000000`

Leave the port **private**, as it is. Whoever can open it is the admin of this lab.

## What is in this folder
| File | What it does |
|---|---|
| `devcontainer.json`, `Dockerfile` | the machine: its size, Docker, the tools, the one open port |
| `start.sh` | installs everything with the scripts CI uses ([deploy/k3s](../deploy/k3s/README.md)), lets shoppers in, says when to begin |
| `shoppers.sh` | twenty shoppers, all the time |
| `break.sh` | puts in one of the four faults without a button, with the lab's own runner ([chaos](../chaos/README.md)) |
| `door/` | opens the page for you already logged in as the demo admin |
| `docker-hub.toml` | where the cluster gets Docker Hub's images from: a public copy first |

Why it is built this way: [ADR 0047](../docs/adr/0047-the-lab-in-a-codespace.md).
