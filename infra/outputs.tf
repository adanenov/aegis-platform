output "minio_console_url" {
  description = "MinIO Web Console URL"
  value       = "http://s3.aegis.localhost:9001"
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
  description = "Direct Ingress URLs for Aegis Platform services (no port-forward required)"
  value       = <<-EOT
    Aegis Portal:   http://aegis.localhost:8080
    ArgoCD UI:      http://argocd.aegis.localhost:8080  (user: admin)
    ArgoCD Pass:    kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
    Grafana UI:     http://grafana.aegis.localhost:8080 (user: admin)
    Prometheus UI:  http://prometheus.aegis.localhost:8080
    MinIO S3 UI:    http://s3.aegis.localhost:9001      (user: ${var.minio_root_user})
  EOT
}
