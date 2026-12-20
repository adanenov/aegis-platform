# Как устроена и работает Aegis Platform (Шпаргалка к защите)

## 1. Общая картина простыми словами

Ты построил **мини-продакшн DevOps-платформу** целиком на одном ноутбуке. Она состоит из **4 слоёв**, которые напрямую закрывают 3 части названия твоего диплома:

1. **Автоматизация инфраструктуры (IaC — `infra/`):**
   - `k3d` создал внутри Docker **3 виртуальных сервера (ноды)** Kubernetes: 1 управляющий (`server-0`) и 2 рабочих (`agent-0`, `agent-1`).
   - `OpenTofu` (форк Terraform) автоматически поднял локальное S3-хранилище **MinIO** и установил в кластер все платформенные сервисы через Helm (**ArgoCD**, **Argo Rollouts**, **Prometheus + Grafana**, **Velero**).
   - Вместо 2 часов ручной настройки по инструкциям всё поднимается одной командой `make infra-up`.

2. **Само приложение (`app/` + `gitops/`):**
   - Веб-сервис **Aegis Tracker** (FastAPI + PostgreSQL) работает в кластере сразу в **2 копиях (подах)** на разных нодах.
   - У него есть:
     - `/health` — Kubernetes проверяет «жив ли контейнер» (если завис — перезапустит);
     - `/ready` — Kubernetes проверяет «есть ли связь с PostgreSQL» (если БД упала — трафик на под не пустит);
     - `/metrics` — отдаёт счётчики запросов, ошибок и времени ответа для Prometheus.

3. **Непрерывная доставка (CI/CD + GitOps — `.github/workflows/ci.yml` + `gitops/`):**
   - **GitHub Actions (CI):** при каждом `git push` в папку `app/` сам запускает линтер `ruff`, тесты `pytest`, собирает Docker-образ, сканирует его на уязвимости (**Trivy**), загружает в **GHCR** (`ghcr.io/adanenov/aegis-app`) и **сам меняет версию образа** в `gitops/charts/aegis-app/values.yaml`.
   - **ArgoCD (GitOps):** постоянно смотрит в твой GitHub-репозиторий. Как только `values.yaml` изменился — ArgoCD сам применяет изменения в кластере. Если кто-то руками удалит сервис в кластере, `selfHeal: true` вернёт его обратно.
   - **Argo Rollouts (Canary + Auto-Rollback):** обновляет приложение не «всё сразу», а плавно: сначала выкатывает 1 новую реплику (50% трафика), ждёт 20 секунд и спрашивает у **Prometheus**, не вырос ли процент 5xx ошибок. Если ошибок >= 5% — **сам откатывает назад**.

4. **Наблюдаемость и восстановление после сбоев (`monitoring/` + `dr/`):**
   - **Prometheus** каждые 10 секунд забирает `/metrics` с подов приложения и метрики с нод.
   - **Grafana** рисует дашборд **Aegis Platform — Service & Reliability Overview** (загружен автоматически как ConfigMap, без ручного импорта).
   - **Velero + MinIO:** раз в 6 часов (или по команде `make backup`) копирует весь `namespace app` вместе с диском (PVC) PostgreSQL в S3-бакет `velero-backups`. Команда `make restore` восстанавливает всё после полного удаления.

---

## 2. Какие 4 окна открыть и что там показывать

| № | Сервис | Как открыть | Что там видно |
|---|---|---|---|
| 1 | **Приложение (сайт)** | Просто открой `http://localhost:8080` | `Version` (хэш коммита), `Pod` (имя пода — меняется при F5), `DB: connected`, записи из PostgreSQL |
| 2 | **ArgoCD (GitOps)** | `kubectl -n argocd port-forward svc/argocd-server 8081:80` → `http://localhost:8081` (логин `admin`, пароль через `kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' \| base64 -d; echo`) | Живая схема всех ресурсов кластера (`Rollout`, `Pod`, `Postgres`, `Service`, `Ingress`), статус `Synced` и `Healthy` |
| 3 | **Grafana (Мониторинг)** | `kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80` → `http://localhost:3000` (`admin` / `aegisgrafana123`) | Дашборд `Aegis Platform — Service & Reliability Overview`: RPS, 5xx %, Latency P95, CPU/RAM, число нод и реплик |
| 4 | **MinIO (S3 бэкапы)** | Просто открой `http://localhost:9001` (`aegisadmin` / `aegisminio123`) | Бакет `velero-backups` — там физически лежат архивы бэкапов Kubernetes и PostgreSQL |

---

## 3. Что происходит в каждом сценарии (пошагово)

### Сценарий А: Обычное обновление сайта (CI/CD + GitOps)
1. Ты правишь код или дизайн в `app/static/index.html` и делаешь `git push`.
2. GitHub Actions за ~89 сек прогоняет `ruff` → `pytest` → собирает Docker-образ → сканирует `Trivy` → пушит в GHCR → коммитит новый тег в `gitops/charts/aegis-app/values.yaml`.
3. ArgoCD видит новый коммит и запускает обновление в Kubernetes.
4. Argo Rollouts выкатывает Canary-под, проверяет в Prometheus, что 5xx = 0%, и завершает выкатку без простоя.
5. Ты нажимаешь F5 на `http://localhost:8080` — там уже новый дизайн и новый `Version`.

### Сценарий Б: Задеплоили баг (`make chaos-rollback`)
1. Выкатывается версия с `FAULT_RATE=0.8` (80% запросов падают с ошибкой 500).
2. Под нагрузкой `k6` эти 500-е попадают в `/metrics` → их забирает Prometheus.
3. Argo Rollouts запускает `AnalysisRun` (`aegis-error-rate-check`), видит ошибку > 5%, **прерывает релиз за 45 сек** и возвращает трафик на старую стабильную версию.

### Сценарий В: Сгорел сервер / нода (`make chaos-node`)
1. `docker stop k3d-aegis-agent-0` жёстко выключает 1 из 3 нод кластера.
2. За **47 сек** Kubernetes помечает ноду `NotReady`.
3. После таймаута эвакуации Kubernetes сам пересоздаёт потерянные поды на оставшихся здоровых нодах (полное автовосстановление за **408 сек** без участия человека).

### Сценарий Г: Всё удалили — восстановление БД (`make backup` → `make restore`)
1. `make backup` сохраняет все манифесты `namespace app` и файлы БД PostgreSQL в MinIO (`velero-backups`).
2. `make restore` полностью удаляет `namespace app` (и сайт, и БД исчезают), затем Velero скачивает бэкап из MinIO, поднимает PostgreSQL с теми же данными и запускает `aegis-app`.
3. Итог: полное восстановление (**RTO**) за **85 секунд**, все записи в БД целы.
