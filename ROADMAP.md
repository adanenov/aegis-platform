# Roadmap: Aegis Platform

## Этап 0. Подготовка окружения и трекера
- [x] Создать структуру репозитория `aegis-platform`
- [x] Добавить `README.md`, `ROADMAP.md`, `.gitignore`, `Makefile`
- [x] Установить CLI-инструменты на Arch Linux (`kubectl`, `helm`, `k3d`, `opentofu`, `trivy`, `k6`, `github-cli`)
- [x] Создать репозиторий на GitHub (`adanenov/aegis-platform`)

## Этап 1. Демо-приложение (FastAPI + PostgreSQL + Web UI)
- [x] CRUD API на FastAPI + подключение к PostgreSQL
- [x] Простой Web UI (отображение версии, `HOSTNAME` пода, записей из БД)
- [x] Эндпоинты `/health`, `/ready` и `/metrics` (Prometheus)
- [x] Управляемый режим симуляции сбоев (`FAULT_RATE`) для демонстрации автоотката
- [x] Unit-тесты (`pytest`), multi-stage `Dockerfile` (non-root) и локальный `docker-compose.yml`

## Этап 2. Инфраструктура как код (IaC)
- [x] OpenTofu / Terraform конфигурация: Docker-сеть, MinIO (S3), 3-узловой кластер `k3d` (1 server + 2 agents)
- [x] Декларативная установка платформенного слоя (ArgoCD, Argo Rollouts, kube-prometheus-stack, Velero) через Helm
- [x] Команды `make infra-up` / `make infra-down` и замер времени развёртывания с нуля

## Этап 3. Непрерывная доставка (CI/CD + GitOps)
- [x] Helm-чарт приложения (`gitops/charts/aegis-app`) с PostgreSQL, Probes, Resource limits и `Rollout` (Argo Rollouts)
- [x] GitHub Actions: lint (`ruff`) → `pytest` → Docker build → `Trivy` scan → push в GHCR → GitOps update
- [x] ArgoCD Application с `autoSync` и `selfHeal: true`
- [x] Argo Rollouts `AnalysisTemplate` (автооткат при росте 5xx ошибок в Prometheus > 5%)

## Этап 4. Наблюдаемость и Disaster Recovery
- [x] Дашборд Grafana (RPS, 5xx, Latency P95, CPU/RAM, реплики) как код (JSON)
- [x] Alertmanager: алерты на падение пода/ноды, 5xx и сбой бэкапа создают инциденты в портале (Telegram — по шаблону `monitoring/alertmanager-telegram.yaml.example`, не подключён)
- [x] Velero + MinIO: регулярные бэкапы namespace `app` и PVC PostgreSQL
- [x] DR-скрипт `dr/restore.sh` (`make backup` / `make restore`) и проверка восстановления

## Этап 5. Эксперименты, Chaos-тестирование и метрики
- [x] Сценарий 1: IaC vs ручное развёртывание (493 сек с нуля / 106 сек повторно)
- [x] Сценарий 2: CI/CD доставка новой версии (89 сек CI + GitOps)
- [x] Сценарий 3: Падение ноды `k3d` под нагрузкой `k6` (вход на упавшей ноде: простой ~6 мин → ~47 сек после двух копий Traefik)
- [x] Сценарий 4: Деплой багованной версии (Canary Auto-Rollback за 50 сек, 3 прогона)
- [x] Сценарий 5: Удаление магазина NovaStore + БД и восстановление из MinIO (RTO = 92 сек, 3 прогона)

## Production-апгрейды (выполнено)
- [x] Единый **Aegis Control Portal (IDP)** с 3 вкладками и живым опросом Prometheus/ArgoCD/MinIO/PostgreSQL
- [x] **Traefik Ingress (`*.aegis.localhost`)** для Portal, ArgoCD, Grafana и Prometheus (без `port-forward`)
- [x] **Least-privilege Kubernetes RBAC** и живая вкладка **SRE** (реальные бэкапы Velero, `AnalysisRuns`, алерты Prometheus)
- [x] **Kubernetes Hardening:** HPA (2→5), PDB, PostgreSQL `NetworkPolicy`, `SecurityContext` (`readOnlyRootFilesystem`), `tolerationSeconds: 30`
- [x] **DevSecOps CI:** Trivy Secret & IaC Misconfig scan + `helm lint` в GitHub Actions
- [x] **Alertmanager → Incident Management Webhook** (`/api/alerts/webhook`): автосоздание и автозакрытие инцидентов в PostgreSQL
- [x] **Вход в портал:** просмотр открыт, изменения только для администратора; алерты принимаются по токену
- [x] **Безопасность:** пароли генерируются вне git (`scripts/secrets.sh`), MinIO доступен только локально, PostgreSQL без root, Trivy блокирует сборку при HIGH/CRITICAL
- [x] Продуктовый `README.md` с CI-бейджем и `LICENSE` (MIT)

## Этап 6. Пояснительная записка и защита
- [ ] Архитектурные схемы и таблицы «До / После» (DORA, RTO, RPO, MTTR)
- [ ] Резервное видео-демо (2 минуты)
- [ ] Презентация (10–12 слайдов) и ответы на вопросы комиссии
