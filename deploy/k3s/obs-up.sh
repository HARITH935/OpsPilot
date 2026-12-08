#!/usr/bin/env bash
# Brings up the observability stack on the cluster made by kind-up.sh (step 6.1a, ADR 0015): Prometheus, Grafana,
# Alertmanager, kube-state-metrics and the Prometheus Operator, all in opspilot-obs — and since 6.2a Jaeger (traces),
# Loki (logs) and the OpenTelemetry Collector in front of both; since 6.5 our dashboards and SLO alert rules.
#   deploy/k3s/obs-up.sh            then: deploy/k3s/obs-check.sh
# Deliberately NOT part of kind-up.sh: the stack costs ~1 GB of memory, and on the 8 GB laptop the shop already uses
# what there is (ADR 0009). In CI it runs next to the shop; locally, run it on its own cluster to look around.
# Safe to run again (helm upgrade --install).
set -euo pipefail
cd "$(dirname "$0")/../.."

# Grafana's login comes from a Secret, like every other password (deploy/docker/.env → Secret)
deploy/k3s/secrets-from-env.sh

# One upstream chart, at a fixed version, with our values. 92.16.1 is the newest chart release that is two weeks old
# (released 2026-10-30); it installs Prometheus Operator v0.94.2. Its CRDs (Prometheus, ServiceMonitor, ...) come
# with it: Helm 4 applies them server-side, which the huge Prometheus CRD needs.
# --wait only waits for the chart's own Deployments; Prometheus and Alertmanager are built afterwards BY the
# operator, so they are waited for separately below (same as PostgreSQL and Kafka in shop-up.sh).
helm upgrade --install --reset-values obs kube-prometheus-stack \
  --repo https://prometheus-community.github.io/helm-charts --version 92.16.1 \
  --namespace opspilot-obs --values deploy/k3s/kube-prometheus-stack-values.yaml --wait --timeout 15m

# Waits for a pod the operator creates: first until it exists at all, then until it is Ready.
wait_for() {
  local what=$1 selector=$2
  echo "waiting for $what..."
  for _ in $(seq 1 60); do
    [[ -n $(kubectl get pods --namespace opspilot-obs --selector "$selector" --output name 2>/dev/null) ]] && break
    sleep 5
  done
  kubectl wait --namespace opspilot-obs --for=condition=Ready pod --selector "$selector" --timeout=10m
}
wait_for Prometheus   app.kubernetes.io/name=prometheus
wait_for Alertmanager app.kubernetes.io/name=alertmanager

# Traces and logs (6.2a): the two stores first, then the Collector that forwards to them. Each chart at a fixed
# version that is at least two weeks old; the settings and the reasons are in the values files.
helm upgrade --install --reset-values jaeger jaeger \
  --repo https://jaegertracing.github.io/helm-charts --version 4.20.0 \
  --namespace opspilot-obs --values deploy/k3s/jaeger-values.yaml --wait --timeout 5m
# Loki's chart moved to the grafana-community repository (Grafana's own repo stopped publishing it)
helm upgrade --install --reset-values loki loki \
  --repo https://grafana-community.github.io/helm-charts --version 21.6.0 \
  --namespace opspilot-obs --values deploy/k3s/loki-values.yaml --wait --timeout 5m
helm upgrade --install --reset-values otel-collector opentelemetry-collector \
  --repo https://open-telemetry.github.io/opentelemetry-helm-charts --version 0.183.2 \
  --namespace opspilot-obs --values deploy/k3s/otel-collector-values.yaml --wait --timeout 5m

# Our own dashboards and SLO alert rules (6.5): ConfigMaps Grafana's sidecar loads, and a PrometheusRule the operator
# hands to Prometheus. Nothing to wait for: they are plain objects, picked up within about a minute.
helm upgrade --install --reset-values monitoring deploy/helm/monitoring --namespace opspilot-obs

kubectl get pods --namespace opspilot-obs
