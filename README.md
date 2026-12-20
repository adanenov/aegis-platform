# Aegis Platform

**Қазақша:** «DevOps қағидаттары негізінде IT-инфрақұрылымды автоматтандыру, үздіксіз жеткізу және ақаулардан қалпына келтіру платформасын әзірлеу»  
**Русский:** «Разработка платформы автоматизации IT-инфраструктуры, непрерывной доставки и восстановления после сбоев на основе принципов DevOps»  
**English:** “Development of a Platform for IT Infrastructure Automation, Continuous Delivery, and Failure Recovery Based on DevOps Principles”

---

## Архитектура

- **IaC:** OpenTofu / Terraform + k3d (3-узловой Kubernetes кластер: 1 server + 2 agents) + MinIO (S3)
- **CI/CD & GitOps:** GitHub Actions (lint, pytest, Docker build, Trivy, GHCR) + Helm + ArgoCD + Argo Rollouts (Canary + Auto-Rollback)
- **Observability:** Prometheus + Grafana + Alertmanager (Telegram)
- **Disaster Recovery:** Velero + MinIO + автоматизированные DR-скрипты
- **Demo App:** Python (FastAPI) + PostgreSQL + Web UI

## Структура репозитория

```text
aegis-platform/
├── .github/workflows/  # CI-пайплайны GitHub Actions
├── app/                # Демо-приложение (FastAPI + PostgreSQL + Web UI)
├── infra/              # Terraform / OpenTofu (k3d, MinIO, платформенные чарты)
├── gitops/             # Helm-чарт, ArgoCD Applications, Argo Rollouts
├── dr/                 # Velero, расписания бэкапов и скрипты восстановления
├── monitoring/         # Дашборды Grafana и правила алертов Prometheus
├── experiments/        # Chaos-тесты, k6 нагрузка, сбор метрик
├── docs/               # Схемы и таблицы для пояснительной записки
├── Makefile            # Единые команды управления платформой
└── ROADMAP.md          # Поэтапный план реализации
```

## Быстрый старт (проверка окружения)

```bash
make check-tools
```

Подробный пошаговый план разработки находится в [ROADMAP.md](./ROADMAP.md).
