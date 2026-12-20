variable "kubeconfig_path" {
  description = "Path to kubeconfig file"
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "Kubernetes context created by k3d"
  type        = string
  default     = "k3d-aegis"
}

variable "docker_network_name" {
  description = "Shared Docker network between k3d cluster and MinIO"
  type        = string
  default     = "aegis-net"
}

variable "minio_root_user" {
  description = "MinIO root username"
  type        = string
  default     = "aegisadmin"
}

variable "minio_root_password" {
  description = "MinIO root password (dev/local only)"
  type        = string
  default     = "aegisminio123"
  sensitive   = true
}

variable "velero_bucket" {
  description = "S3 bucket name for Velero backups"
  type        = string
  default     = "velero-backups"
}

variable "grafana_admin_password" {
  description = "Grafana admin password (dev/local only)"
  type        = string
  default     = "aegisgrafana123"
  sensitive   = true
}
