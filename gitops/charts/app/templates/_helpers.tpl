{{/* Образ платформы для служебных задач: в чужом образе может не быть ни Python, ни shell.
     Задан здесь, а не в values, чтобы приложение не могло его подменить. */}}
{{- define "app.toolImage" -}}
ghcr.io/adanenov/aegis-app:7c75b96
{{- end }}

{{- define "app.labels" -}}
app.kubernetes.io/part-of: {{ .Values.name }}
app.kubernetes.io/managed-by: aegis-platform
{{- end }}

{{- define "app.restricted" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop:
    - ALL
{{- end }}

{{- define "app.toolPodSecurity" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end }}

{{- define "app.toolResources" -}}
requests:
  cpu: 20m
  memory: 32Mi
limits:
  cpu: 200m
  memory: 128Mi
{{- end }}
