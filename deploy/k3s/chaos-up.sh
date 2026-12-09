#!/usr/bin/env bash
# Chaos Mesh on the cluster (step 7.1, ADR 0018): the tool that breaks things on purpose for Phase 7's scenarios.
# CI only (the chaos workflow): it needs the three-node cluster, which is too big for the laptop.
#   deploy/k3s/kind-up.sh && deploy/k3s/shop-up.sh && deploy/k3s/chaos-up.sh && deploy/k3s/chaos-check.sh
# Its namespace chaos-mesh is the one "privileged" namespace (deploy/k8s/namespaces.yaml); what it may touch is fenced
# in by deploy/k3s/chaos-mesh-values.yaml (only namespaces annotated chaos-mesh.org/inject=enabled: opspilot-apps).
set -euo pipefail
cd "$(dirname "$0")/../.."

kubectl apply -f deploy/k8s/namespaces.yaml   # the chaos-mesh namespace and opspilot-apps' annotation (kind-up.sh did too)

# The chart brings Chaos Mesh's object types (PodChaos, NetworkChaos, StressChaos, ...) in its crds/ folder.
# 2.8.8, not the newest 2.8.9: a release has to be two weeks old before we take it (ADR 0018).
helm upgrade --install chaos-mesh chaos-mesh --repo https://charts.chaos-mesh.org --version 2.8.8 \
  --namespace chaos-mesh --values deploy/k3s/chaos-mesh-values.yaml --wait --timeout 10m

kubectl get pods --namespace chaos-mesh --output wide
