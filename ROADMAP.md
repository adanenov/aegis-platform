# Roadmap: Aegis Platform

## Этап 0. Подготовка окружения и трекера
- [x] Создать структуру репозитория `aegis-platform`
- [x] Добавить `README.md`, `ROADMAP.md`, `.gitignore`, `Makefile`
- [ ] Установить CLI-инструменты на Arch Linux (`kubectl`, `helm`, `k3d`, `opentofu`, `trivy`, `k6`, `github-cli`)
- [ ] Создать репозиторий на GitHub и настроить GitHub Projects (доску задач)

## Этап 1. Демо-приложение (FastAPI + PostgreSQL + Web UI)
- [ ] CRUD API на FastAPI + подключение к PostgreSQL
- [ ] Простой Web UI (отображение версии, `HOSTNAME` пода, записей из БД)
- [ ] Эндпоинты `/health`, `/ready` и `/metrics` (Prometheus)
- [ ] Управляемый режим симуляции сбоев (`FAULT_RATE`) для демонстрации автоотката
- [ ] Unit-тесты (`pytest`), multi-stage `Dockerfile` (non-root) и локальный `docker-compose.yml`

## Этап 2. Инфраструктура как код (IaC)
- [ ] OpenTofu / Terraform конфигурация: Docker-сеть, MinIO (S3), 3-узловой кластер `k3d` (1 server + 2 agents)
- [ ] Декларативная установка платформенного слоя (ArgoCD, Argo Rollouts, kube-prometheus-stack, Velero) через Helm
- [ ] Команды `make infra-up` / `make infra-down` и замер времени развёртывания с нуля

## Этап 3. Непрерывная доставка (CI/CD + GitOps)
- [ ] Helm-чарт приложения (`gitops/charts/app`) с PostgreSQL, Probes, Resource limits и `Rollout` (Argo Rollouts)
- [ ] GitHub Actions: lint (`ruff`) → `pytest` → Docker build → `Trivy` scan → push в GHCR → GitOps update
- [ ] ArgoCD Application с `autoSync` и `selfHeal: true`
- [ ] Argo Rollouts `AnalysisTemplate` (автооткат при росте 5xx ошибок в Prometheus > 5%)

## Этап 4. Наблюдаемость и Disaster Recovery
- [ ] Дашборд Grafana (RPS, 5xx, Latency P95, CPU/RAM, реплики) как код (JSON)
- [ ] Alertmanager + Telegram-бот (алерты на падение пода/ноды, 5xx, сбой бэкапа)
- [ ] Velero + MinIO: регулярные бэкапы namespace `app` и PVC PostgreSQL
- [ ] DR-скрипт `dr/restore.sh` (`make backup` / `make restore`) и проверка восстановления

## Этап 5. Эксперименты, Chaos-тестирование и метрики
- [ ] Сценарий 1: IaC vs ручное развёртывание (время развёртывания)
- [ ] Сценарий 2: CI/CD доставка новой версии (Lead Time, zero-downtime)
- [ ] Сценарий 3: Падение ноды `k3d` под нагрузкой `k6` (замер MTTR)
- [ ] Сценарий 4: Деплой багованной версии (время детекции и Auto-Rollback)
- [ ] Сценарий 5: Удаление namespace `app` + БД и восстановление из MinIO (замер RTO и RPO)

## Этап 6. Пояснительная записка и защита
- [ ] Архитектурные схемы и таблицы «До / После» (DORA, RTO, RPO, MTTR)
- [ ] Резервное видео-демо (2 минуты)
- [ ] Презентация (10–12 слайдов) и ответы на вопросы комиссии
