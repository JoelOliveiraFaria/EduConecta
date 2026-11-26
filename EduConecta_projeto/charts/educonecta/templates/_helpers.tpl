{{/* Etiquetas comuns a todos os objetos do chart. */}}
{{- define "educonecta.labels" -}}
app.kubernetes.io/part-of: educonecta
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end }}

{{/* Imagem completa: <registo>/<nome>:<tag> */}}
{{- define "educonecta.image" -}}
{{- printf "%s/%s:%s" .root.Values.image.registry .svc.image .svc.tag -}}
{{- end }}

{{/* MONGO_URI que o Auth usa, conforme o modo do MongoDB. */}}
{{- define "educonecta.mongoUri" -}}
{{- if eq .Values.mongodb.mode "local" -}}
{{- printf "mongodb://%s:%s@mongodb:27017/?authSource=admin" (required "secrets.mongoRootUsername é obrigatório em mode=local" .Values.secrets.mongoRootUsername | urlquery) (required "secrets.mongoRootPassword é obrigatório em mode=local" .Values.secrets.mongoRootPassword | urlquery) -}}
{{- else if eq .Values.mongodb.mode "atlas" -}}
{{- required "secrets.mongoAtlasUri é obrigatório em mode=atlas" .Values.secrets.mongoAtlasUri -}}
{{- else -}}
{{- fail "mongodb.mode tem de ser atlas ou local" -}}
{{- end -}}
{{- end }}
