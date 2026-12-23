# ADR 0033 — Phase 10 PR C: fix pull requests, tested in a sandbox that reaches nothing

- **Status:** Accepted (Harith, 2026-12-20: "Pod in the cluster", "Workflow's own token", "Unit + web tests", all three
  as recommended)
- **Date:** 2026-12-20
- **Builds on:** [ADR 0031](0031-plan-and-approval.md) (CODE_FIX_PR and CONFIG_FIX_PR plans), [ADR 0032](0032-executor-recovery-postmortem.md)
  (the executor, the Remediator, the postmortem), Part B §B5.2 (executor → PR), CLAUDE.md §9 ("code fixes tested in a
  network-restricted sandbox before a PR", "auto-merge forbidden")
- **Changes:** CLAUDE.md §8 gets a namespace (`opspilot-sandbox`); §9's executor rights grow by creating Jobs and
  ConfigMaps there (still no patch or delete there, no delete anywhere)

## Context
After PR A and B, an approved CODE_FIX_PR or CONFIG_FIX_PR plan ended the graph: nothing wrote the fix. C02 and C03's
accepted remediations are fixes (C02 a code bug, C03 a missing index: a migration), and C07's diagnosis in the
acceptance run was one too. Three questions had to be settled first: where the fix's tests run, what may open the pull
request, and which tests a sandbox without Docker can run.

## Decisions
1. **The sandbox is a one-off Job in its own namespace, started by the executor** (Harith's choice). `opspilot-sandbox`
   has the restricted Pod Security level and a default-deny NetworkPolicy with no allow at all: the build reaches
   nothing, not even DNS. The policy reaches a new pod a few seconds after it starts (kind's policy controller lets a
   pod it doesn't know yet through: CI's probe found the API's address open at its start, closed a moment later), so
   `run.sh` first waits until the Kubernetes API's address refuses it, and runs nothing of the fix if that takes
   over a minute (fail-closed). Each fix is a ConfigMap (the files) and a Job `fix-<id>`: no ServiceAccount token, non-root,
   every capability dropped, 1 CPU / 1.5 Gi requested, 2.5 Gi limit, stopped after 15 min (`activeDeadlineSeconds`),
   removed by Kubernetes an hour after it ends (`ttlSecondsAfterFinished`; the ConfigMap stays: the executor has no
   delete verb). The executor gets a second Role, in that namespace only: create and get ConfigMaps and Jobs, list
   pods, read pod logs. The agent's own rights don't change.
2. **The image carries everything the build needs.** `deploy/sandbox/Dockerfile`: the JDK, the `services/` sources at
   one commit, and a Maven repository filled at build time (`run.sh --warm` compiles every module and runs two modules'
   tests, so Surefire's own runner is fetched too). In the Job, `run.sh` copies the fix's files over the sources (only
   the target service's `src/main` or `src/test`; it refuses anything else), runs `./mvnw --offline -pl <service> -am
   verify`, and prints a short summary: the test totals, each failure with its message, a compile error's file and
   line. The image is built in CI and loaded into the kind cluster, never published.
3. **Unit and web tests only** (Harith's choice). Tests that need Docker (Testcontainers, `@ServiceConnection`: 51
   classes) are skipped by name; there is no Docker in a pod. So a migration is compiled into the service but never
   run against Postgres in the sandbox (C03's fix): the pull request says which tests ran.
4. **The pull request comes from the executor, with the workflow's own token** (Harith's choice). Only the executor
   holds the write token (`EXECUTOR_GITHUB_TOKEN`, a Secret named in the chart); the agent never gets one. A passed fix
   becomes a branch `opspilot/fix-<incident>` from the sandbox's commit, one commit through GitHub's Git Data API, a
   pull request labelled `opspilot-autofix`. Never merged by anything: a human reviews it. GitHub runs no workflows on
   a pull request opened with a workflow's token, so its text carries the sandbox's summary; CI runs once a human
   pushes to it. The executor's egress allows DNS only when the token is set (GitHub on 443 was already allowed).
5. **The same fix twice runs once.** The Job is named after the fix's id; asked again (a lost answer, a restarted
   agent), the executor finds the Job and answers its state. A pull request already open on the branch is found, not
   opened again.
6. **The agent writes the fix with two questions to the model** (`app/fixer.py`): which files to read (at most 4, from
   the service's file list), then the edits. The files are read whole, straight from GitHub at the sandbox's commit
   (`FIX_SOURCE_COMMIT`), read-only: the github tool server's answers stop at 4 KB. An edit is search and replace (an
   exact passage that occurs once, or an empty search for a new file), so the model never rewrites a whole file and
   can't drop a line by accident. Edits that don't fit are sent back once with the reason. Every edit is checked as
   the executor checks it again: only the target service's `src/main` or `src/test` (a config fix: `src/main/resources`),
   at most 10 files of 100 KB.
7. **One more attempt, told why.** `execute` writes the fix and starts the sandbox; `verify_fix` waits (an
   `interrupt()`, as `verify_recovery`) while the Remediator asks the executor every 15 s. Failed tests on the first
   attempt send the run back to `execute`, which writes the fix again, shown the first attempt's diff and the
   sandbox's summary, under its own id. No answer within 20 minutes counts as failed.
8. **The incident ends `escalated` either way.** A pull request changes nothing in the shop until a human merges and
   releases it; without one, a human writes the fix. The postmortem names the pull request and says what the sandbox
   did not test. A later look that reaches the same fix plan hands the incident to a human, as in ADR 0032 addendum 3.
9. **The fix's model calls have their own budget.** Each attempt starts at 0 against the per-look budget (200 000
   tokens), so a long investigation can't starve the fix; the day's budget, the cache and the kill switch apply as to
   every call. At most 3 calls an attempt, 2 attempts: 6 calls for one incident. The edits' answer may be 8 192 tokens.

## Consequences
- An approved fix plan now spends Gemini quota (about 20–60k tokens an attempt, by the files' size).
- Writing the fix holds the incident's lock for a minute or two (two or three model calls in the Remediator): its alerts
  wait meanwhile, and an admin's answer is told "busy".
- Proven in CI by `deploy/k3s/sandbox-check.sh` (the `k8s` job): the RBAC, a probe pod that reaches nothing from the
  sandbox, a harmless fix that passes, a breaking one that fails naming its test, the same fix twice. With no GitHub
  token there, the passed fix says so instead of opening a pull request.
- Left for 10.4c: wiring the `chaos` workflow's remediate run for C02 and C03 (write permissions only there). In such a
  run `agent-up.sh` also hands the job's token to the agent's read-only github tool server, which only sends GETs, but
  the token could write: to be settled then.

## Addendum 1 — the remediate run for fix pull requests (10.4c, 2026-12-21)
Harith: "go" to wiring C02 and C03 into the remediate run, then "Agent too" for the token (below).

1. **The remediate button takes its scenarios.** `remediate_scenarios` (default `C01 C05 C07`, 10.6's; `C02 C03` for
   the fix pull requests), one cluster each, checked against `chaos/scenarios/` before anything runs (1 to 4 ids).
2. **Only the remediate clusters get a token that can write.** Job permissions can't depend on an input, so every
   cluster's steps moved to a reusable workflow, `chaos-lab.yml`, called by two jobs of `chaos.yml`: `chaos` (pull
   requests, main, grading; read-only, as before) and `remediate` (`contents: write`, `pull-requests: write`). A
   called workflow's jobs get the caller job's token, so `chaos-lab.yml` sets no permissions. The checkout keeps no
   credentials (`persist-credentials: false`).
3. **In a remediate run the agent's tools get the job's token too** (Harith's choice). Decision 4 said the agent never
   gets one: that still holds outside remediate runs, where the job's token is read-only. Inside one, the executor
   gets it to open the pull request, and the agent's github tool and its fix reader get it to read. Without a token,
   GitHub allows 60 requests an hour per address, shared by CI runners (one of three early `mcp-check.sh` runs was
   refused), and a refused read would waste the run's Gemini quota. The agent's code only sends GETs, and the
   executor runs the same image, so keeping the token from the agent protected little. The token ends with the job.
4. **The sandbox's image is built only in remediate runs** (`sandbox-up.sh` before `agent-up.sh`, `SANDBOX=true`).
5. **A fix's verdict is its pull request.** The stand-in records it (`pull_request` in the scenario's result), and
   the run's summary links it. The stand-in never merges anything.

## Addendum 2 — the first fix written for a real incident, and a test that pins the bug (2026-12-23)
Run [51331581808](https://github.com/HARITH935/OpsPilot/actions/runs/51331581808) (C02, C03, C07;
[results](../../agent/results/remediate-2026-12-23/README.md)). C02 was diagnosed correctly, its plan approved, and the
fixer wrote two fixes. The sandbox failed both on the same test, so no pull request was opened: **0 of 2 again.**

1. **The loop works up to the verdict:** a fix from the model, its tests with the network closed, one more attempt told
   why, then a stop and a human. Opening the pull request from an incident is still not shown.
2. **C02 is not a fair test as it stands.** `ProductServiceTest` requires the leaky cache to stay broken, so a fix that
   makes the cache work must change that test too. The agent may do so and didn't. In the other direction, comments in
   `LocalProductCache.java` name the two bugs, which gives the answer away.
3. **Nothing was changed after seeing this.** Taking the names out of the comments and keeping the tests that pin a
   chaos fault out of the verdict would change the exam in both directions. It needs Harith's decision, and any new
   run spends Gemini quota. (Decided the same day: addendum 3.)

## Addendum 3 — C02 made a fair test (2026-12-23)
In run 51331581808 the agent's fix for C02 failed on a test that requires the leaky cache to stay broken, while comments in
the source named both bugs. Harith: "ok" to changing both, without a new run.

1. **Tests that keep a chaos fault broken are `*FaultTest` classes.** They say "the fault is still there", so a correct
   fix breaks them. For now that is `LeakyCacheFaultTest`: three tests from `LocalProductCacheTest`, one from
   `ProductServiceTest`. Every normal build runs them, so the lab can't lose its fault unnoticed.
2. **The sandbox removes them before the fix's files go in,** and its summary names them. Removed, not skipped: they use
   the faulty code's insides, so a fix could stop them from compiling. Before, not after: a fix can't escape a test by
   giving its own this name. **The cost:** on such a pull request normal CI is red until a human deletes the class.
   The sandbox's words, which the pull request carries, say so.
3. **The source no longer gives the answer.** The comments and the start-up warning in `LocalProductCache` don't name the
   bugs, and the fixer's file list leaves `*FaultTest` out. The explanation moved into `LeakyCacheFaultTest`.
4. **What still hints:** the flag's name, `chaos.leaky-cache`. It is part of the scenario, its recordings and the Deployment,
   so it stays. The diagnosis never sees it (`common.LAB` hides the lab's names); the fixer does, after the diagnosis.
5. **Checked without the model:** the change the agent's second fix made (key by SKU, no buffer), put through `run.sh`,
   passes. `sandbox-check.sh`'s failing example is now a cache that stores although it is switched off.
6. **Results before and after this are not the same exam.** C02's earlier misses stay as reported.
