# ADR 0038 — Phase 5.2: Sealed Secrets are not built, and why

- **Status:** Accepted (Harith, 2026-12-23: asked "worth doing?", then "go with your recommendation")
- **Date:** 2026-12-23
- **Builds on:** [ADR 0010](0010-postgres-on-kubernetes.md) (Sealed Secrets moved to Phase 5; the sealing key dies with
  every cluster), [ADR 0016](0016-publish-without-a-cloud-vm.md) (no cloud VM: the CI kind cluster is the only cluster)
- **Changes:** Phase 5 task 2 ("Sealed Secrets for all credentials, replacing `secrets-from-env.sh` on the cluster") is
  **not done**. Part B's mention of Sealed Secrets stays as the design for a real cluster, which does not exist.

## Context
A Sealed Secret is a Secret encrypted with a key that exists only inside one cluster, so the encrypted file can sit in Git.
The only cluster here is the CI kind cluster, which is deleted at the end of every run. Reading the repository for this
decision showed:
- The CI cluster's passwords are **random per run**: the workflow copies `.env.example` and replaces every `change-me`
  with `openssl rand`, masked in the log. They protect nothing that outlives the run.
- The credentials that are real (the Gemini key, the Langfuse keys, the GitHub OAuth client secret) already live as **GitHub
  Actions secrets**, which is where a CI cluster should read them from.
- Sealed files in Git would only open in a cluster that holds the same sealing key. For a cluster rebuilt every run that
  means one long-lived key, restored each time from a GitHub secret. That key could decrypt every sealed credential in the
  repository: someone must create it and guard it (security-sensitive, and Harith's to do), and a leak is worse than
  today's state, where nothing in Git can be decrypted at all.
- It adds a controller to the cluster, a key-restore step to every run, and fixed passwords instead of random ones.

## Decision
**Do not build Sealed Secrets.** `secrets-from-env.sh` stays the way the CI cluster gets its Secrets. Nothing real is
protected by sealing throwaway values, and the real ones are already in the right store.

## Consequences
- Phase 5 task 2 is marked not done, with this reason. Task 12.1's leftover "the client secret as a Sealed Secret + the
  settings in the Helm chart" stays open: the gateway's login is shown on a laptop (12.1), not deployed in the cluster.
- **What is lost, said plainly:** the Sealed Secrets skill is not demonstrated in this repository, and a real cluster
  would need it (or an equivalent: External Secrets, SOPS). ADR 0016's "GitOps experience" list is then Argo CD and image
  tags through Git (5.1), not Sealed Secrets.
- **The smaller alternative, if wanted later:** install the controller in CI, generate the sealing key inside the run, seal
  one value with `kubeseal`, apply it and check the controller makes the Secret. It shows the mechanism, not secrecy, and
  would be described that way. It needs the controller approved as a new tool.

## Addendum: 5.3, the in-cluster Locust Deployment, is not built either (2026-12-23)
Same reason: there is no cluster that lives between runs (ADR 0016). The traffic with a daily pattern exists and has been
used: `loadgen/daily.py` run by `normal-traffic.yml` from the runner against the CI cluster (Phase 8's data). A Deployment
inside the cluster would add a workload to every `k8s` run for traffic nobody watches, and a normal-traffic baseline no
check reads. Closed on Harith's "ok" to the recommendation; reopening it is cheap if a persistent cluster ever exists.

