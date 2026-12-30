# ADR 0047 — The lab in a Codespace

- **Status:** Accepted (Harith, 2026-12-29: wants to break the shop with their own hands and watch it being repaired)
- **Date:** 2026-12-29
- **Builds on:** [ADR 0016](0016-publish-without-a-cloud-vm.md) (point 6: a Codespace is the heavy machine), [ADR
  0040](0040-the-live-lab.md) ("Break it yourself"), [ADR 0041](0041-the-command-center-on-the-cluster.md) (the page on
  the cluster)
- **Changes:** a new folder, `.devcontainer/`, and two options of the lab's runner (`chaos/run.py --until-repaired` and
  `--shop-has-shoppers`). Nothing in the shop or in OpsPilot. ADR 0040's "only on the CI cluster" is now "on the CI
  cluster, or on a cluster of your own"

## Context
Everything real happened where nobody could touch it. A GitHub runner builds the cluster, a script presses the button,
another script answers the plan, and an hour later the machine is gone. The public page replays recordings. The laptop
has 8 GB of memory, and the lab's machine uses 9.

A **Codespace** is a machine borrowed from GitHub, with an editor in the browser. A free account gets 120 core-hours a
month: 30 hours on 4 cores and 16 GB, the size of the runner. Without a payment method GitHub stops at that limit.

## Decision
1. **One command, and CI's own scripts.** `.devcontainer/start.sh` runs the same `deploy/k3s/*.sh` as the `chaos`
   workflow, so every chaos run also tests what the Codespace installs. What it adds: it looks at the machine first,
   goes on where a failed try stopped, waits until the detector knows what normal looks like, and says where to click.
2. **One Kubernetes node, not three, and no leftovers.** Each node keeps its own copy of every image. Three took 42 GB
   of disk in all and one took 30. Half of what was left were copies nobody needs once an image is in the cluster, so
   the script deletes them after every step: 22 GB at most, 15 at the end. What the pods reserve fits on one node (2.8
   of 4 CPUs).
3. **Docker goes where the room is.** A Codespace's own disk has 32 GB, but GitHub's images take a part of it: people
   had [8](https://github.com/orgs/community/discussions/49782) to
   [18 GB](https://github.com/orgs/community/discussions/46496) free. Its `/tmp` is a second disk of 44 GB, nearly
   empty. If only that one has the 24 GB the lab needs, the script moves Docker there. The price: GitHub
   [empties `/tmp`](https://docs.github.com/en/codespaces/developing-in-a-codespace/persisting-environment-variables-and-temporary-files)
   when a Codespace stops, and the next start builds the cluster again.
4. **A door that logs in** (`.devcontainer/door`, about 100 lines of Python without a library). The page knows one
   login, GitHub's, and that needs an OAuth app with the Codespace's own address, which is new every time. But whoever
   opens a Codespace's private port has already logged in to GitHub, as its owner. So the door puts the demo admin's
   token into every request, in the cookie the gateway's login would have set. The gateway still checks it, its rule
   against forged writes included. Only six named headers and one cookie pass; GitHub's own cookie for the port stays
   outside.
5. **The Codespace's GitHub token stays outside too.** It may write to the repository, and only the executor may ever
   hold such a token. The agent reads the public repository without one, like any visitor. So this lab opens no pull
   requests, and it has no sandbox to test a fix in.
6. **The Gemini key is a Codespaces secret.** GitHub asks for it when the Codespace is made and keeps it in the person's
   account. The script asks Google first whether the key is right, and switches the model on only when everything is
   ready: neither costs a token. From then on the agent may use a million tokens a day, not three: the free quota is one
   for everything that uses the same key. That is enough for about three faults. In the nine repair runs of 29 December
   one took 239 000 to 459 000, because a rejected plan and a false alarm cost as much as a right answer. The guide says
   how to raise it.
7. **Twenty shoppers, all the time.** In an empty shop nothing can look wrong. And C07 slows down the reader of a queue:
   with the orders of five shoppers it nearly keeps up, and the fault doesn't show
   ([ADR 0044](0044-a-c07-that-always-shows.md)). Twenty don't seem to make more work for the model: in 40
   calm minutes the false alarms of five opened 3 incidents, those of twenty 2. One machine each, so a hint and no more.
8. **All twelve faults.** The page has a button for the eight public ones. The other four go in from the terminal
   (`break.sh`), with the lab's own runner, which can now wait until somebody has repaired the fault. C03 and C06 only
   show while people page through long order lists, so `break.sh` sends such shoppers in 12 minutes before. The four are
   closed to strangers (ADR 0040), and here there are none.
9. **It writes a line a minute, for two hours.** GitHub stops a Codespace after 30 minutes without a key pressed or a
   line in a terminal, and using the page doesn't count. After two hours it goes quiet, so a forgotten one doesn't eat
   the month.
10. **Images of Docker Hub from Google's public copy first** (`mirror.gcr.io`), from Docker Hub if it lacks one. Docker
    Hub lets an address download [100 in six hours](https://docs.docker.com/docker-hub/usage/pulls/), and Codespaces
    share theirs. All ten images the lab takes from there are on the copy.

## The proof
Five try-outs on GitHub's runners, 29 and 30 December 2026, in the same container, built from this folder with GitHub's
own tool (`devcontainer`). **The Gemini model was off**, so they say nothing about how often OpsPilot is right.

| Tried | What happened |
|---|---|
| From nothing to READY, twelve times | 31 to 45 minutes, up to 10 GB of memory; 22 GB of disk since point 2's clean-up |
| C01 by the button, in a real browser through the door | noticed 30 s after the fault; 16 s after the rollback the page said "over" |
| All twelve faults | each went in, showed in its own signal and came out again: eight by the button, C03, C06, C09 and C10 with `break.sh` |
| OpsPilot notices | an alarm within two minutes after every fault. A calm shop has one every 4 to 8 minutes too, so this proves little: the graded runs measure it |
| Approving while C10 is in (a broken gateway key) | still possible: the old gateway keeps running, and the door gets through |
| Three faults taken out early, by restarting the button's service | gone within 5 seconds |
| Stopped and opened again | the same cluster comes back, READY after 19 minutes, shoppers in the shop |
| 18 GB free, and 41 on `/tmp` | Docker moved there; after a stop that emptied `/tmp` it moved again and built a new cluster |
| A wrong Gemini key | refused after 5 seconds |
| Without Docker Hub | READY after 32 minutes, every image from the public copy |

Where a rollback was due, a script did it by hand, in place of an approved plan. What the green ticks didn't show, only
the output did: after a stop no shoppers came back, with five shoppers C07 couldn't show, and `break.sh` ended in an
error text. All three were fixed and tried again.

**Not tested: a real Codespace.** Only a person with an account can open one.

## Consequences
- Anybody with a GitHub account and a free Gemini key can run the whole platform, on their own free hours.
- **Whoever can open the port is the admin.** GitHub keeps it private unless somebody changes that by hand. What they
  could reach is a throwaway shop with random passwords, and the day's million tokens.
- It takes 31 to 45 minutes until the first fault can go in: 14 for the installation, the rest until the detector has 10
  minutes of complete data for every service, and then 6 without an alarm. After 20 noisy ones it starts anyway.
- **A false alarm can cost as much as a fault.** So with the model on, a calm shop uses up tokens too. The lab is
  something to start, use and delete, not to leave running.
- A Codespace that was stopped starts its cluster again, or builds a new one if it is gone. Either way the detector has
  to see its 10 minutes of data again.

## Not chosen
- **An OAuth app for every Codespace:** a login like the real one, for ten minutes of clicking each time.
- **A login form for the demo users on the page:** a second login in the product, for one machine nobody else can open.
- **A smaller lab on the laptop:** without the monitoring there is nothing to detect with, and with it 8 GB are too few.
- **A prebuilt Codespace:** starts faster, and costs storage every day of the month.
- **A repair without a person's yes:** never (ADR 0031), however private the machine.
