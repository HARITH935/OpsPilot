{{/* Labels that pick the pod: used by the Deployment, the Service and the NetworkPolicy, and by the gateway's own
     network rule (deploy/helm/opspilot, networkPolicy.chaosApi) */}}
{{- define "chaosApi.selectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/* Labels on everything this chart creates */}}
{{- define "chaosApi.labels" -}}
{{ include "chaosApi.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/part-of: opspilot
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end }}
