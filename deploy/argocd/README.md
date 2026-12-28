# deploy/argocd

Argo CD on the CI cluster ([ADR 0037](../../docs/adr/0037-argo-cd-on-the-ci-cluster.md)). Only the `k8s` workflow has it.

| File | What |
|---|---|
| [namespace.yaml](namespace.yaml) | the `argocd` namespace (Pod Security "restricted") and its network rules: closed by default, DNS, its own pods, and TCP 443 / 6443 out (GitHub, the API server) |
| [../k3s/argocd-values.yaml](../k3s/argocd-values.yaml) | settings for the upstream chart (argo-cd 10.20.6 = Argo CD v3.6.4, images pinned by digest): controller, repo server and Redis only, no UI |
| [../k3s/argocd-up.sh](../k3s/argocd-up.sh) | applies the namespace, installs the chart |
| [opspilot.yaml](opspilot.yaml) | (5.1b) the `opspilot` AppProject (this repo, `opspilot-apps`, no cluster-wide objects) and Application (`deploy/helm/opspilot`, automated sync, `skipTests`) |
| [dashboard.yaml](dashboard.yaml) | (12.8, [ADR 0041](../../docs/adr/0041-the-command-center-on-the-cluster.md)) the `command-center` AppProject (`opspilot-agent`, only the four kinds the page's chart has) and the `dashboard` Application (`deploy/helm/dashboard`, automated sync **with** self-heal) |
| [../k3s/argocd-app-up.sh](../k3s/argocd-app-up.sh) | (5.1b) applies one of the two with the run's Git ref and waits until Argo reports Synced + Healthy; `shop-up.sh` calls it when `SHOP_VIA_ARGOCD=true`, `dashboard-up.sh` when `DASHBOARD_VIA_ARGOCD=true` |
| [../k3s/shop-test.sh](../k3s/shop-test.sh) | (5.1b) the shop's own test: `helm test opspilot`, or the same test Pod run by hand when Argo deployed the shop (no Helm release) |
| [../k3s/argocd-check.sh](../k3s/argocd-check.sh) | pods ready and unrestarted, CRDs there, no Application yet, the repo server sees this run's commit on GitHub, and plain HTTP out is refused |

Built in slices (ADR 0037): **5.1a** installs it, **5.1b** adds the `opspilot` Application and project (the `k8s` workflow
deploys the shop's apps through it), **5.1c** the self-heal and revision checks. Run it in CI, not on the 8 GB laptop (ADR 0009).
