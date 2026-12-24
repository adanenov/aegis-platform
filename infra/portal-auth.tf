# Вход администратора в портал и токен, которым Alertmanager подписывает алерты

resource "kubernetes_secret" "portal_auth" {
  metadata {
    name      = "aegis-portal-auth"
    namespace = kubernetes_namespace.platform["app"].metadata[0].name
  }

  data = {
    ADMIN_PASSWORD = var.portal_admin_password
    SESSION_KEY    = var.portal_session_key
    WEBHOOK_TOKEN  = var.portal_webhook_token
  }
}

resource "kubernetes_secret" "alertmanager_webhook" {
  metadata {
    name      = "aegis-webhook-token"
    namespace = kubernetes_namespace.platform["monitoring"].metadata[0].name
  }

  data = {
    token = var.portal_webhook_token
  }
}
