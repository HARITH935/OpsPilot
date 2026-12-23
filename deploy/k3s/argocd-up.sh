#!/usr/bin/env bash
# Installs Argo CD on the cluster made by kind-up.sh (step 5.1a, ADR 0037): the application controller, the repo server
# and Redis in the argocd namespace. It manages nothing yet (5.1b gives it the shop's chart to look after).
#   deploy/k3s/argocd-up.sh         then: deploy/k3s/argocd-check.sh
# Only the k8s workflow runs it: Argo CD is not part of kind-up.sh, so the chaos lab and the normal-traffic runs get
# a cluster without it. Safe to run again (helm upgrade --install).
set -euo pipefail
cd "$(dirname "$0")/../.."

# The namespace (Pod Security "restricted") and its closed-by-default network rules, before anything is installed in it
kubectl apply -f deploy/argocd/namespace.yaml

# argo-helm's chart, at a fixed version that is at least two weeks old (10.20.6 was released 2026-12-08); it installs
# Argo CD v3.6.4. Its CRDs (Application, AppProject) come with it. --wait waits for the chart's Deployments and the
# controller, and for the Job that makes Redis' password.
helm upgrade --install --reset-values argocd argo-cd \
  --repo https://argoproj.github.io/argo-helm --version 10.20.6 \
  --namespace argocd --values deploy/k3s/argocd-values.yaml --wait --timeout 10m

kubectl get pods --namespace argocd
