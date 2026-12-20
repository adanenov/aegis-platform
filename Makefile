.PHONY: help check-tools app-venv app-lint app-test app-up app-down infra-up infra-status infra-down gitops-bootstrap app-status obs-apply backup restore backups-list load-test chaos-node chaos-rollback portal-ports

REQUIRED_TOOLS := docker git python3 kubectl helm k3d tofu trivy k6 gh
CLUSTER_NAME   := aegis
DOCKER_NET     := aegis-net

help: ## Показать доступные команды
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

check-tools: ## Проверить наличие необходимых DevOps-инструментов
	@echo "Проверка установленных инструментов:"
	@for tool in $(REQUIRED_TOOLS); do \
		if command -v $$tool >/dev/null 2>&1; then \
			printf "  [OK]      %s\n" "$$tool"; \
		else \
			printf "  [MISSING] %s\n" "$$tool"; \
		fi; \
	done

app-venv: ## Создать virtualenv и установить зависимости для разработки
	cd app && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

app-lint: ## Проверить код приложения линтером ruff
	cd app && .venv/bin/ruff check src tests

app-test: ## Запустить unit-тесты приложения (pytest)
	cd app && .venv/bin/pytest -v

app-up: ## Запустить приложение + PostgreSQL локально через Docker Compose
	cd app && docker compose up --build -d

app-down: ## Остановить локальный Docker Compose стенд
	cd app && docker compose down -v

infra-up: ## Поднять всю инфраструктуру с нуля (k3d + MinIO + ArgoCD + Monitoring + Velero)
	@START_TS=$$(date +%s); \
	echo "==> [1/3] Docker network $(DOCKER_NET)..."; \
	docker network inspect $(DOCKER_NET) >/dev/null 2>&1 || docker network create $(DOCKER_NET); \
	echo "==> [2/3] k3d cluster $(CLUSTER_NAME) (1 server + 2 agents)..."; \
	k3d cluster list | grep -q "^$(CLUSTER_NAME) " || k3d cluster create --config infra/k3d-cluster.yaml; \
	echo "==> [3/3] OpenTofu init & apply..."; \
	cd infra && tofu init -upgrade && tofu apply -auto-approve; \
	END_TS=$$(date +%s); \
	echo ""; \
	echo "=============================================="; \
	echo " Aegis Platform поднята за $$((END_TS - START_TS)) сек."; \
	echo "=============================================="; \
	tofu output -raw access_instructions

infra-status: ## Показать статус нод кластера и платформенных подов
	@echo "=== Nodes ==="
	@kubectl get nodes -o wide
	@echo ""
	@echo "=== Platform Pods ==="
	@kubectl get pods -A | grep -E "NAMESPACE|argocd|argo-rollouts|monitoring|velero|app"

infra-down: ## Полностью удалить инфраструктуру (OpenTofu destroy + k3d delete)
	-cd infra && tofu destroy -auto-approve
	-k3d cluster delete $(CLUSTER_NAME)
	-docker network rm $(DOCKER_NET)

gitops-bootstrap: ## Подключить приложение в ArgoCD (GitOps auto-sync)
	kubectl apply -f gitops/argocd-app.yaml
	@echo "ArgoCD Application 'aegis-app' применено. Проверь статус: make app-status"

app-status: ## Показать статус Rollout, подов, Ingress и AnalysisRun в namespace app
	@echo "=== ArgoCD Application ==="
	@kubectl -n argocd get application aegis-app 2>/dev/null || true
	@echo ""
	@echo "=== Rollout & Pods (namespace: app) ==="
	@kubectl -n app get rollout,pods,svc,ingress,analysisrun -o wide 2>/dev/null || true

obs-apply: ## Применить алерты Prometheus, дашборд Grafana и расписание бэкапов Velero
	kubectl apply -f monitoring/prometheus-rules.yaml
	kubectl apply -f monitoring/grafana-dashboard-cm.yaml
	kubectl apply -f dr/backup-schedule.yaml
	@echo "Observability и DR-расписание применены!"

backup: ## Создать немедленный бэкап namespace app (включая PostgreSQL PVC) в MinIO
	bash dr/backup.sh

restore: ## Восстановить namespace app и БД из последнего бэкапа Velero с замером RTO
	bash dr/restore.sh

backups-list: ## Показать список бэкапов и восстановлений Velero
	@kubectl -n velero get backups,restores,schedules

load-test: ## Запустить нагрузочный тест k6 на 30 секунд (8 VUs)
	k6 run experiments/load-test.js

chaos-node: ## Эксперимент #3: отказ worker-ноды k3d под нагрузкой k6
	bash experiments/chaos-node-failure.sh

chaos-rollback: ## Эксперимент #4: багованный Canary-релиз -> автооткат по Prometheus
	bash experiments/chaos-canary-rollback.sh

portal-ports: ## Пробросить порты ArgoCD (:8081), Grafana (:3000) и Prometheus (:9090) для Control Portal
	@echo "Открываю порты для Aegis Control Portal (нажми Ctrl+C чтобы остановить):"
	@echo "  Portal:     http://localhost:8080"
	@echo "  ArgoCD:     http://localhost:8081"
	@echo "  Grafana:    http://localhost:3000"
	@echo "  Prometheus: http://localhost:9090"
	@echo "  MinIO (S3): http://localhost:9001"
	@trap 'kill 0' INT TERM; \
	kubectl -n argocd port-forward svc/argocd-server 8081:80 >/dev/null 2>&1 & \
	kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80 >/dev/null 2>&1 & \
	kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090 >/dev/null 2>&1 & \
	wait
