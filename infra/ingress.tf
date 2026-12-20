# Production-style Ingress routing via k3s Traefik (*.aegis.localhost -> 127.0.0.1)

resource "kubernetes_ingress_v1" "argocd" {
  depends_on = [helm_release.argocd]

  metadata {
    name      = "argocd-ingress"
    namespace = kubernetes_namespace.platform["argocd"].metadata[0].name
    labels = {
      "managed-by" = "opentofu"
      "project"    = "aegis-platform"
    }
  }

  spec {
    ingress_class_name = "traefik"

    rule {
      host = "argocd.aegis.localhost"
      http {
        path {
          path      = "/"
          path_type = "Prefix"
          backend {
            service {
              name = "argocd-server"
              port {
                number = 80
              }
            }
          }
        }
      }
    }
  }
}

resource "kubernetes_ingress_v1" "grafana" {
  depends_on = [helm_release.kube_prometheus_stack]

  metadata {
    name      = "grafana-ingress"
    namespace = kubernetes_namespace.platform["monitoring"].metadata[0].name
    labels = {
      "managed-by" = "opentofu"
      "project"    = "aegis-platform"
    }
  }

  spec {
    ingress_class_name = "traefik"

    rule {
      host = "grafana.aegis.localhost"
      http {
        path {
          path      = "/"
          path_type = "Prefix"
          backend {
            service {
              name = "monitoring-grafana"
              port {
                number = 80
              }
            }
          }
        }
      }
    }
  }
}

resource "kubernetes_ingress_v1" "prometheus" {
  depends_on = [helm_release.kube_prometheus_stack]

  metadata {
    name      = "prometheus-ingress"
    namespace = kubernetes_namespace.platform["monitoring"].metadata[0].name
    labels = {
      "managed-by" = "opentofu"
      "project"    = "aegis-platform"
    }
  }

  spec {
    ingress_class_name = "traefik"

    rule {
      host = "prometheus.aegis.localhost"
      http {
        path {
          path      = "/"
          path_type = "Prefix"
          backend {
            service {
              name = "monitoring-kube-prometheus-prometheus"
              port {
                number = 9090
              }
            }
          }
        }
      }
    }
  }
}
