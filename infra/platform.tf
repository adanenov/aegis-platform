locals {
  namespaces = toset(["argocd", "argo-rollouts", "monitoring", "velero", "app"])
}

resource "kubernetes_namespace" "platform" {
  for_each = local.namespaces

  metadata {
    name = each.value
    labels = {
      "managed-by" = "opentofu"
      "project"    = "aegis-platform"
    }
  }
}

# 1. ArgoCD (GitOps Controller)
resource "helm_release" "argocd" {
  name       = "argocd"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argo-cd"
  version    = "7.8.2"
  namespace  = kubernetes_namespace.platform["argocd"].metadata[0].name
  timeout    = 600

  values = [
    yamlencode({
      configs = {
        params = {
          "server.insecure" = true
        }
      }
      dex = {
        enabled = false
      }
      notifications = {
        enabled = false
      }
      applicationSet = {
        enabled = false
      }
      controller = {
        resources = {
          requests = { cpu = "100m", memory = "256Mi" }
          limits   = { memory = "512Mi" }
        }
      }
      server = {
        resources = {
          requests = { cpu = "50m", memory = "128Mi" }
          limits   = { memory = "256Mi" }
        }
      }
      repoServer = {
        resources = {
          requests = { cpu = "50m", memory = "128Mi" }
          limits   = { memory = "256Mi" }
        }
      }
    })
  ]
}

# 2. Argo Rollouts (Canary + Auto-Rollback)
resource "helm_release" "argo_rollouts" {
  name       = "argo-rollouts"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argo-rollouts"
  version    = "2.39.0"
  namespace  = kubernetes_namespace.platform["argo-rollouts"].metadata[0].name
  timeout    = 300

  values = [
    yamlencode({
      controller = {
        replicas = 1
        resources = {
          requests = { cpu = "50m", memory = "64Mi" }
          limits   = { memory = "256Mi" }
        }
      }
      dashboard = {
        enabled = true
        resources = {
          requests = { cpu = "25m", memory = "32Mi" }
          limits   = { memory = "128Mi" }
        }
      }
    })
  ]
}

# 3. Observability: Prometheus + Grafana + Alertmanager
resource "helm_release" "kube_prometheus_stack" {
  name       = "monitoring"
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "kube-prometheus-stack"
  version    = "69.5.1"
  namespace  = kubernetes_namespace.platform["monitoring"].metadata[0].name
  timeout    = 600

  values = [
    yamlencode({
      kubeControllerManager = { enabled = false }
      kubeScheduler         = { enabled = false }
      kubeEtcd              = { enabled = false }
      kubeProxy             = { enabled = false }

      grafana = {
        adminPassword = var.grafana_admin_password
        "grafana.ini" = {
          "auth.anonymous" = {
            enabled  = true
            org_role = "Viewer"
          }
        }
        resources = {
          requests = { cpu = "50m", memory = "128Mi" }
          limits   = { memory = "384Mi" }
        }
      }

      prometheus = {
        prometheusSpec = {
          retention                               = "3d"
          serviceMonitorSelectorNilUsesHelmValues = false
          podMonitorSelectorNilUsesHelmValues     = false
          ruleSelectorNilUsesHelmValues           = false
          resources = {
            requests = { cpu = "100m", memory = "256Mi" }
            limits   = { memory = "768Mi" }
          }
        }
      }

      alertmanager = {
        config = {
          global = {
            resolve_timeout = "2m"
          }
          route = {
            group_by        = ["alertname", "severity"]
            group_wait      = "10s"
            group_interval  = "30s"
            repeat_interval = "1h"
            receiver        = "aegis-webhook"
            routes = [
              {
                matchers = ["alertname = \"Watchdog\""]
                receiver = "null"
              },
              {
                matchers = ["alertname = \"InfoInhibitor\""]
                receiver = "null"
              }
            ]
          }
          receivers = [
            {
              name = "null"
            },
            {
              name = "aegis-webhook"
              webhook_configs = [
                {
                  url           = "http://aegis-app.app.svc.cluster.local/api/alerts/webhook"
                  send_resolved = true
                  http_config = {
                    authorization = {
                      credentials_file = "/etc/alertmanager/secrets/aegis-webhook-token/token"
                    }
                  }
                }
              ]
            }
          ]
        }
        alertmanagerSpec = {
          secrets = [kubernetes_secret.alertmanager_webhook.metadata[0].name]
          resources = {
            requests = { cpu = "25m", memory = "64Mi" }
            limits   = { memory = "192Mi" }
          }
        }
      }
    })
  ]
}

# 4. Disaster Recovery: Velero backed by local MinIO (S3)
resource "helm_release" "velero" {
  name       = "velero"
  repository = "https://vmware-tanzu.github.io/helm-charts"
  chart      = "velero"
  version    = "8.4.0"
  namespace  = kubernetes_namespace.platform["velero"].metadata[0].name
  timeout    = 300
  depends_on = [docker_container.minio_bucket_init]

  values = [
    yamlencode({
      upgradeCRDs = false
      cleanUpCRDs = false
      kubectl = {
        image = {
          repository = "registry.k8s.io/kubectl"
          tag        = "v1.35.0"
        }
      }
      initContainers = [
        {
          name            = "velero-plugin-for-aws"
          image           = "velero/velero-plugin-for-aws:v1.11.0"
          imagePullPolicy = "IfNotPresent"
          volumeMounts = [
            {
              mountPath = "/target"
              name      = "plugins"
            }
          ]
        }
      ]
      configuration = {
        defaultVolumesToFsBackup = true
        backupStorageLocation = [
          {
            name     = "default"
            provider = "aws"
            bucket   = var.velero_bucket
            config = {
              region           = "us-east-1"
              s3ForcePathStyle = "true"
              s3Url            = "http://aegis-minio:9000"
            }
          }
        ]
      }
      credentials = {
        useSecret = true
        secretContents = {
          cloud = <<-EOT
            [default]
            aws_access_key_id=${var.minio_root_user}
            aws_secret_access_key=${var.minio_root_password}
          EOT
        }
      }
      snapshotsEnabled = false
      metrics = {
        enabled        = true
        serviceMonitor = { enabled = true }
      }
      deployNodeAgent = true
      resources = {
        requests = { cpu = "50m", memory = "128Mi" }
        limits   = { memory = "384Mi" }
      }
      # 384Mi не хватало: агент был убит (OOM) посреди восстановления базы
      nodeAgent = {
        resources = {
          requests = { cpu = "50m", memory = "128Mi" }
          limits   = { memory = "1Gi" }
        }
      }
    })
  ]
}
