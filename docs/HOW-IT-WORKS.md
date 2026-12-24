# Как устроена и работает Aegis Platform (Актуальная шпаргалка к защите)

## 1. Общая картина простыми словами

Ты построил **полноценную production-grade DevOps-платформу (Internal Developer Platform)** на одном ноутбуке. Она состоит из **4 слоёв**, которые напрямую закрывают 3 части названия твоего диплома:

1. **Автоматизация инфраструктуры (IaC — `infra/`):**
   - `k3d` создаёт внутри Docker **3 виртуальных сервера (ноды)** Kubernetes: 1 управляющий (`server-0`) и 2 рабочих (`agent-0`, `agent-1`).
   - `OpenTofu` автоматически поднимает локальное S3-хранилище **MinIO**, маршрутизацию **Traefik Ingress** (`*.aegis.localhost`) и все платформенные сервисы через Helm (**ArgoCD**, **Argo Rollouts**, **Prometheus + Grafana + Alertmanager**, **Velero**).
   - Вся инфраструктура поднимается одной командой `make infra-up`.

2. **Aegis Control Portal + Incident Management (`app/` + `gitops/`):**
   - Единый веб-портал на `http://aegis.localhost:8080` (FastAPI + PostgreSQL 16). Смотреть можно без входа, менять инциденты и запускать проверки может только администратор (пароль покажет `make portal-urls`). Вкладки:
     - **Обзор платформы:** живая телеметрия из Prometheus, статусы всех сервисов и прямые ссылки на них.
     - **Трекер инцидентов (мини-PagerDuty):** принимает вебхуки от **Prometheus Alertmanager** (`/api/alerts/webhook`), автоматически создаёт инциденты `[AUTO]` при сбое и сам закрывает их при восстановлении (`resolved`).
     - **SRE & Восстановление:** через read-only Kubernetes **RBAC** (`ServiceAccount` + `ClusterRole`) в реальном времени показывает список бэкапов **Velero**, историю Canary-проверок **Argo Rollouts** и активные алерты **Prometheus**.
   - **Hardening в Kubernetes:** `HPA` (масштабирование 2→5 подов), `PDB` (`minAvailable: 1`), `NetworkPolicy` (доступ к PostgreSQL `:5432` только от `aegis-app`), `SecurityContext` (`runAsNonRoot`, `readOnlyRootFilesystem: true`, `drop: ALL`), быстрый failover (`tolerationSeconds: 30`).

3. **Непрерывная доставка и DevSecOps (`.github/workflows/ci.yml` + `gitops/`):**
   - **GitHub Actions (CI):** запускает `ruff`, `pytest` (8 тестов), `helm lint`, скан секретов и IaC (`Trivy fs`), сборку Docker-образа, скан образа (`Trivy image`), загрузку в **GHCR** и автоматическое обновление тега в `gitops/charts/aegis-app/values.yaml`.
   - **ArgoCD (GitOps):** синхронизирует кластер с GitHub (`autoSync` + `selfHeal: true`).
   - **Argo Rollouts (Canary + Auto-Rollback):** выкатывает новую версию на половину подов, сам отправляет на неё проверочные запросы и до 5 раз замеряет долю 5xx в Prometheus только по новым подам (без `/health` и `/ready`). Два замера >= 5% — автоматический откат; если метрик нет, выкатка встаёт на паузу.

4. **Наблюдаемость и восстановление после сбоев (`monitoring/` + `dr/`):**
   - **Prometheus** каждые 10 сек забирает `/metrics` и проверяет 4 правила алертов (`AegisHighErrorRate`, `AegisHighLatencyP95`, `AegisReplicasDegraded`, `AegisNodeNotReady`).
   - **Alertmanager** шлёт вебхуки в `/api/alerts/webhook` (автоинциденты) и поддерживает уведомления в Telegram.
   - **Grafana** автоматически загружает дашборд **Aegis Platform — Service & Reliability Overview** из ConfigMap.
   - **Velero + MinIO:** раз в 6 часов (или по `make backup`) сохраняет `namespace app` и том PostgreSQL в S3-бакет `velero-backups`; `make restore` восстанавливает всё после полного удаления.

---

## 2. Прямые адреса всех сервисов (Traefik Ingress, без `port-forward`)

| № | Сервис | Адрес | Что показывать на защите |
|---|---|---|---|
| 1 | **Aegis Control Portal** | `http://aegis.localhost:8080` | Главный экран IDP: живые KPI, 6 сервисов, автоинциденты, живые таблицы Velero и Rollouts |
| 2 | **ArgoCD (GitOps)** | `http://argocd.aegis.localhost:8080` (`admin`) | Живое дерево ресурсов кластера, статус `Synced / Healthy` и история откатов |
| 3 | **Grafana** | `http://grafana.aegis.localhost:8080` (`admin`) | Графики RPS, 5xx %, Latency P95, CPU/RAM подов и нод |
| 4 | **Prometheus** | `http://prometheus.aegis.localhost:8080` | PromQL-запросы и правила алертов |
| 5 | **MinIO (S3)** | `http://s3.aegis.localhost:9001` (`aegisadmin`) | Бакет `velero-backups` с реальными файлами бэкапов |

*(Пароль ArgoCD и список URL всегда можно вывести командой `make portal-urls`.)*

---

## 3. Подтверждённые замеры (для 3-й главы и презентации)

- **IaC с нуля (`make infra-up`):** 493 сек (~8.2 мин), повторно 106 сек.
- **CI/CD Lead Time (GitHub Actions + Trivy + GHCR + GitOps):** 2–2.5 мин, с canary-проверкой около 4–5 мин.
- **Canary Auto-Rollback (`make chaos-rollback`):** 50 сек в среднем (48–51, 3 прогона), 81.5–82.3% запросов успешны.
- **Отказ ноды с Traefik (`experiments/node-outage.py`):** сайт недоступен около 47 сек вместо ~6 мин после перехода на две копии Traefik.
- **Disaster Recovery (`make restore`):** **RTO = 92 сек** в среднем (84–96, 3 прогона), заказы восстановлены полностью.
