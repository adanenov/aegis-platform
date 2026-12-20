output "minio_console_url" {
  description = "MinIO Web Console URL"
  value       = "http://localhost:9001"
}

output "minio_api_url" {
  description = "MinIO S3 API URL (internal to Docker network)"
  value       = "http://aegis-minio:9000"
}

output "velero_bucket" {
  description = "S3 bucket used by Velero"
  value       = var.velero_bucket
}

output "access_instructions" {
  description = "Quick commands to access platform UIs"
  value       = <<-EOT
    MinIO Console:  http://localhost:9001  (user: ${var.minio_root_user})
    ArgoCD UI:      kubectl -n argocd port-forward svc/argocd-server 8081:80  -> http://localhost:8081
    ArgoCD Pass:    kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
    Grafana UI:     kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80 -> http://localhost:3000 (user: admin)
    Prometheus UI:  kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090 -> http://localhost:9090
  EOT
}
