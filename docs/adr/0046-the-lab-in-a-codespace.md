# ADR 0046 — The lab in a Codespace

- **Status:** Accepted (Harith, 2026-12-29: wants to break the shop with their own hands and watch it being repaired)
- **Date:** 2026-12-29
- **Builds on:** [ADR 0016](0016-publish-without-a-cloud-vm.md) (point 6: a Codespace is the heavy machine), [ADR
  0040](0040-the-live-lab.md) ("Break it yourself"), [ADR 0041](0041-the-command-center-on-the-cluster.md) (the page on
  the cluster)
- **Changes:** a new folder, `.devcontainer/`. Nothing in the shop or in OpsPilot. ADR 0040's "only on the CI cluster"
  is now "on the CI cluster, or on a cluster of your own"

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
   of disk in all and one took 30, on a machine that has 32. Half of what was left were copies nobody needs once an
   image is in the cluster, so the script deletes them after every step: @@DISK1@@ at the end, @@DISKMAX@@ at most. What
   the pods reserve fits on one node (2.8 of 4 CPUs).
3. **A door that logs in** (`.devcontainer/door`, about 100 lines of Python without a library). The page knows one
   login, GitHub's, and that needs an OAuth app with the Codespace's own address, which is new every time. But whoever
   opens a Codespace's private port has already logged in to GitHub, as its owner. So the door puts the demo admin's
   token into every request, in the cookie the gateway's login would have set. The gateway still checks it, its rule
   against forged writes included. Only six named headers and one cookie pass; GitHub's own cookie for the port stays
   outside.
4. **The Codespace's GitHub token stays outside too.** It may write to the repository, and only the executor may ever
   hold such a token. The agent reads the public repository without one, like any visitor. So this lab opens no pull
   requests, and it has no sandbox to test a fix in.
5. **The Gemini key is a Codespaces secret.** GitHub asks for it when the Codespace is made and keeps it in the person's
   account. The agent may use a million tokens a day here instead of three: the free quota is one for everything that
   uses the same key. That is enough for about three faults: in the runs of 29 December one took 312 000 to 459 000,
   because a rejected plan and a false alarm cost as much as a right answer. The guide says how to raise it.
6. **All twelve faults.** The page has a button for the eight public ones. The other four go in from the terminal
   (`break.sh`), with the lab's own runner. They are closed to strangers (ADR 0040), and here there are none.
7. **It writes a line a minute, for two hours.** GitHub stops a Codespace after 30 minutes without a key pressed or a
   line in a terminal, and using the page doesn't count. After two hours it goes quiet, so a forgotten one doesn't eat
   the month.
8. **Images of Docker Hub from Google's public copy first** (`mirror.gcr.io`), from Docker Hub if it lacks one. Docker
   Hub lets an address download 100 an hour, and Codespaces share theirs. All ten images the lab takes from there are on
   the copy.

## The proof
@@PROOF@@

**Not tested by CI: a real Codespace.** Only a person with an account can open one.

## Consequences
- Anybody with a GitHub account and a free Gemini key can run the whole platform, on their own free hours.
- **Whoever can open the port is the admin.** GitHub keeps it private unless somebody changes that by hand. What they
  could reach is a throwaway shop with random passwords, and the day's million tokens.
- It takes about 35 minutes until the first fault can go in: 12 for the installation, 11 until the detector has 10
  minutes of complete data, and then 6 without an alarm.
- A Codespace that was stopped starts its cluster again. The script waits for it, and builds a new one if it doesn't
  come back. Either way the detector has to see its 10 minutes of data again.

## Not chosen
- **An OAuth app for every Codespace:** a login like the real one, for ten minutes of clicking each time.
- **A login form for the demo users on the page:** a second login in the product, for one machine nobody else can open.
- **A smaller lab on the laptop:** without the monitoring there is nothing to detect with, and with it 8 GB are too few.
- **A prebuilt Codespace:** starts faster, and costs storage every day of the month.
- **A repair without a person's yes:** never (ADR 0031), however private the machine.
