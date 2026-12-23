# deploy/argocd

Argo CD on the CI cluster ([ADR 0037](../../docs/adr/0037-argo-cd-on-the-ci-cluster.md)). Only the `k8s` workflow has it.

| File | What |
|---|---|
| [namespace.yaml](namespace.yaml) | the `argocd` namespace (Pod Security "restricted") and its network rules: closed by default, DNS, its own pods, and TCP 443 / 6443 out (GitHub, the API server) |
| [../k3s/argocd-values.yaml](../k3s/argocd-values.yaml) | settings for the upstream chart (argo-cd 10.20.6 = Argo CD v3.6.4, images pinned by digest): controller, repo server and Redis only, no UI |
| [../k3s/argocd-up.sh](../k3s/argocd-up.sh) | applies the namespace, installs the chart |
| [../k3s/argocd-check.sh](../k3s/argocd-check.sh) | pods ready and unrestarted, CRDs there, no Application yet, the repo server sees this run's commit on GitHub, and plain HTTP out is refused |

Built in slices (ADR 0037): **5.1a** (this) installs it, **5.1b** adds the `opspilot` Application and project, **5.1c** the
self-heal and revision checks. Run it in CI, not on the 8 GB laptop (ADR 0009).
