# ADR 0016 — No card: Phase 5 publishes from CI and GitHub Pages instead of a cloud VM

- **Status:** Accepted
- **Date:** 2026-12-07
- **Follows up:** [ADR 0015](0015-observability-before-go-live.md)

## Context
ADR 0015 deferred Phase 5 "until a usable payment method exists", and predicted this follow-up: *"Phase 8's ≥ 24 h of
normal traffic is the first point where the missing machine really hurts. If no card exists by then, that dataset has
to come from somewhere else, and this ADR gets a follow-up."*

Three and a half weeks later (last commit 2026-11-13, this ADR 2026-12-07) nothing has been committed, and the
situation is now known to be harder than ADR 0015 assumed. The constraints, as stated by the developer:

- **no credit card**, and none expected,
- **no money** for a paid VM, however cheap,
- **no spare machine** — one 8 GB MacBook, which ADR 0009 already established cannot hold this stack.

What the research into alternatives found (2026-12-06/07):

- **Oracle** rejects PIN-based debit, prepaid, virtual and single-use cards by its own FAQ, and Indian community
  reports say RuPay cards are declined at signup regardless of type. Repeated failed attempts trigger a fraud filter
  ("Error Processing Transaction") that further attempts and new accounts make worse.
- **Every other provider** — AWS, Google Cloud, Azure pay-as-you-go, Hetzner, Fly.io, Render, Railway — asks for a
  card as **identity verification**, not as billing. Being willing to pay nothing does not avoid it.
- **Azure for Students** ($100 of credit) genuinely needs **no card and no money**, only an accredited institution's
  email address. It remains the one path to the original Phase 5 and is worth attempting, but it cannot be assumed.
- The **DigitalOcean student credit is reported to have ended on 2026-07-31**, so the GitHub Student Developer Pack no longer offers a
  card-free VM either.
- Unverified but important: one 2026 source reports Oracle's Always Free ARM allowance was **halved to 2 OCPU /
  12 GB**. B8 budgets ~22 GB for the full system. If that report is right, the original Phase 5 plan **no longer fits
  on Oracle's free tier even with a card**, and would need reworking anyway.

The deeper problem is that "deferred, no date" leaves the project looking like it has a hole in the middle, and that
is part of why three weeks passed with no commits. So the question is not "how do we get a free VM" — there is no
honest answer to that — but **what Phase 5 is actually for**:

1. a **public URL** a recruiter can click,
2. **proof** the platform really stands itself up,
3. **GitOps experience** (Argo CD, Sealed Secrets, image tags flowing from CI into Git).

A cloud VM is one way to deliver those three. It is not the only way. Since step 4.5 (ADR 0009) the three-node kind
cluster **in CI** has been the real cluster: every Helm chart, the front door, the NetworkPolicies, the HPAs and the
pod-kill recovery are proven there on every pull request. That covers (2) and most of (3) already.

One new fact changes the local picture too: **GitHub Codespaces includes 120 core-hours per month on a free personal
account** (GitHub's own billing documentation) — about 30 hours of a 4-core / 16 GB machine per month. That is a
machine the 8 GB Mac is not. Caveat: whether a payment method must be on file to *use* that free allowance was **not
confirmed** by the research, only that usage beyond it is billed. Verify before relying on it (step 6.1 is the first
chance), and if a card is required, fall back to CI for the heavy steps as Phases 4 and 6 already do.

## Decision
1. **Phase 5 is re-scoped, not deferred.** "Go Live" becomes **"Publish"**: a public, card-free, cost-free release.
   It keeps the number 5 and **moves to after Phase 12**, because what gets published is the Command Center, which
   Phase 12 builds.
2. **The CI kind cluster stays the only real cluster.** Argo CD (app-of-apps) and Sealed Secrets are built and proven
   there, in the `k8s` workflow, exactly as Phases 4 and 6 are. The GitOps loop — CI builds an image, bumps the tag in
   Git, Argo CD syncs — is demonstrated on that cluster, not on a public one.
3. **The public URL is GitHub Pages**, serving the Command Center as a static build. Free, HTTPS, no card, always up,
   and the repository is already public. It runs in **replay mode**: it plays back incidents **recorded from real runs**
   (CI or local), with their real metrics, real agent reasoning, real evidence and real root causes.
4. **The replay must be labelled as a replay.** Every replayed incident shows that it is a recording and links to the
   run that produced it. The dashboard may never imply that a live system is being watched.
5. **Phase 8's ≥ 24 h of normal telemetry comes from the Docker Compose stack** (step 6.6) left running overnight
   locally or in a Codespace — not from a cloud VM. This is the follow-up ADR 0015 asked for.
   *Replaced by [ADR 0021](0021-phase8-foundations.md) (2026-12-10): the data comes from the CI cluster, where the
   detector runs.*
6. **Codespaces is the heavy machine.** Where a step does not fit in 8 GB, it runs in a Codespace (within the free
   120 core-hours/month) or in CI. The Mac stays the editor.
7. **The headline targets in Part A §1 change**, because two of them can no longer be honestly claimed:
   - "99% uptime of the public demo" is **removed**. It is replaced by: the public dashboard is static and always up;
     the platform itself is stood up and proven on every push in CI.
   - "every push auto-deployed via GitOps" **stays**, scoped to the CI cluster.
   - The accuracy, detection-time, diagnosis-time, remediation and false-positive targets are **unchanged** — all of
     them are measured by the Phase 13 harness, which was always going to run on the CI cluster.
8. **Phase 12's public "Break it yourself" becomes "replay it yourself"** on the public dashboard: a visitor picks a
   scenario and watches a recorded incident unfold. Live injection stays real, on the CI cluster and locally, where
   the chaos whitelist, login and rate-limit rules of §9 still apply and still get built — they are needed for the
   local/CI path and for any future public cluster.
9. **Nothing here forecloses the original plan.** Per ADR 0015 §4 the charts keep their values files, so if a card or
   an Azure for Students account ever appears, going live is adding `values-cloud.yaml` and an Argo CD target — not a
   rewrite. Azure for Students should still be attempted; this ADR is what happens if it is not available.
10. **The committed record is this ADR plus `docs/PROGRESS.md`.** `CLAUDE.md` is gitignored (kept local, Phase 0), so
    its Part A §1 and Part C Phase 5 edits exist only on the developer's machine and cannot be the source of truth.

## Alternatives considered
- **Keep waiting for a card.** Rejected: that is exactly what the last three weeks were, and no date exists. ADR 0015
  already chose waiting once; repeating it costs the project its momentum rather than its correctness.
- **Azure for Students, now.** Not rejected — it is still the first choice for the *original* Phase 5, costs nothing
  and needs no card. It is not the basis of this ADR because it requires an accredited institution's email address,
  which is not confirmed, and because its credit expires after 12 months while this plan does not expire at all.
- **A secured credit card against a fixed deposit** (the standard route in India for someone with no credit history).
  Rejected for now: it needs a ₹10,000–25,000 deposit, which is money the project does not have. It remains the
  durable fix whenever that changes.
- **Pay for a small VM** (Hetzner ~€4–25/month). Rejected twice over: it needs both a payment method and money, and
  Indian signups are reported to need a card or a wire prepayment anyway.
- **A free-tier PaaS** (Render, Fly.io, Railway, Koyeb). Rejected: all of them ask for a card, and none can host
  Kafka, PostgreSQL, an observability stack and a Kubernetes control plane — this is a platform, not an app.
- **The laptop plus a Cloudflare Tunnel** (free, no card, real HTTPS). Rejected: ADR 0009 established that the 8 GB
  Mac cannot run the stack, and a laptop is not on 24/7. It would be the chosen answer if spare hardware existed.
- **Drop the public demo and say nothing about it.** Rejected: the clickable artefact is a large part of why this is a
  portfolio piece. A replay that is honestly labelled keeps most of that value; silence keeps none of it.
- **Fake the live demo** (a public page that pretends to watch a running cluster). Rejected outright: it would be a
  lie to the exact audience the project is built for, and one that any question in an interview would expose.

## Consequences
- **The public artefact is a recording, and must say so.** This is the real cost of this decision. In exchange it is
  free, always up, needs no card, and still shows real data from real runs.
- **"Break it yourself" is no longer live for visitors.** It stays live for the developer and in CI, so the feature is
  still built and still demonstrable in the Phase 14 video.
- **cert-manager, Let's Encrypt, DNS and k3s are not learned.** This is the one genuine skill loss; Argo CD, Sealed
  Secrets, Helm, GitOps, NetworkPolicies, HPAs and the operators all survive on the kind cluster. Worth naming
  honestly in an interview rather than hiding.
- **Phase 13's numbers are unaffected**, since the harness was always going to measure on the CI cluster.
- **The README and the resume must not imply a running production system.** The accurate claim is: "the whole platform
  is stood up and verified on a three-node Kubernetes cluster on every push; the public dashboard replays real
  recorded incidents". That is both true and checkable by anyone, because the CI logs are public.
- **The repository has no public URL until after Phase 12.** The Phase 14 demo video is unaffected — it is recorded
  from a live local or CI run, which is the stronger artefact anyway.
- **If the Oracle 2 OCPU / 12 GB report is correct**, B8's resource budget needs reworking before any future go-live.
  Recorded here so that a card arriving later does not quietly restore a plan that no longer fits.
- **Phase 6 is unaffected and continues as planned** — this ADR changes nothing about the work in progress on
  `feat/6.1a-metrics-stack`.

## Note, 2026-12-26: no demo video
The Phase 14 demo video was dropped. Two consequences above mention it and no longer apply. The recorded incidents on the
public page and the CI logs are what show the platform working. The decision itself is unchanged.

## Note, 2026-12-30: a shop beside the recordings
The public address now opens a first page with two doors: the Command Center, which moved to `/opspilot/`, and DeskBasket, a
pretend shop ([ADR 0042](0042-deskbasket.md), Phase 20). Point 4 holds for both. OpsPilot's side is still a recording and
says so. The shop says on every page that it is a demo and that its orders stay in the visitor's browser. It is still
plain files on GitHub Pages, and nothing there calls a server.
