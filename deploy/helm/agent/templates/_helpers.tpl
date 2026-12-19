{{/* Labels that pick the agent's pod: used by the Deployment, the Service and the NetworkPolicy. The name "agent" is
     also what Postgres' and Kafka's own network rules let in (their values: networkPolicy.clients). */}}
{{- define "agent.selectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/* Labels on everything this chart creates */}}
{{- define "agent.labels" -}}
{{ include "agent.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/part-of: opspilot
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end }}

{{/* The executor's pod (10.3): its own name, so nothing that lets the agent in (Postgres', Kafka's rules) lets it in */}}
{{- define "agent.executorSelectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}-executor
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "agent.executorLabels" -}}
{{ include "agent.executorSelectorLabels" . }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/part-of: opspilot
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end }}
