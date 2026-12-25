.PHONY: help check-tools app-venv app-lint app-test shop-test app-up app-down infra-up infra-status infra-down ingress-ha gitops-bootstrap app-status shop-status obs-apply backup restore backups-list load-test chaos-node chaos-rollback portal-urls secrets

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

app-test: ## Запустить unit-тесты Aegis Portal и NovaStore (pytest)
	cd app && .venv/bin/pytest -v
	cd services/shop && ../../app/.venv/bin/pytest -v

shop-test: ## Запустить линтер и тесты клиента NovaStore
	cd services/shop && ../../app/.venv/bin/ruff check src tests && ../../app/.venv/bin/pytest -v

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
	for i in $$(seq 60); do kubectl get crd helmchartconfigs.helm.cattle.io >/dev/null 2>&1 && break; sleep 2; done; \
	kubectl apply -f infra/traefik-ha.yaml; \
	echo "==> [3/3] OpenTofu init & apply..."; \
	bash scripts/secrets.sh infra; \
	cd infra && tofu init -upgrade && tofu apply -auto-approve; \
	END_TS=$$(date +%s); \
	echo ""; \
	echo "=============================================="; \
	echo " Aegis Platform поднята за $$((END_TS - START_TS)) сек."; \
	echo "=============================================="; \
	tofu output -raw access_instructions

ingress-ha: ## Две копии Traefik на разных нодах (сайты переживают отказ ноды)
	@for i in $$(seq 60); do kubectl get crd helmchartconfigs.helm.cattle.io >/dev/null 2>&1 && break; sleep 2; done
	kubectl apply -f infra/traefik-ha.yaml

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

secrets: ## Создать недостающие пароли (существующие не меняются, в git не попадают)
	bash scripts/secrets.sh infra
	bash scripts/secrets.sh db

gitops-bootstrap: ## Подключить в ArgoCD портал, магазин и приложения клиентов из aegis-apps
	bash scripts/secrets.sh db
	kubectl apply -f gitops/argocd-app.yaml
	kubectl apply -f gitops/argocd-shop.yaml
	kubectl apply -f gitops/tenants.yaml
	@echo "Портал, магазин и репозиторий aegis-apps подключены к ArgoCD"

app-status: ## Показать статус Aegis Portal и NovaStore в кластере
	@echo "=== ArgoCD Applications ==="
	@kubectl -n argocd get applications 2>/dev/null || true
	@echo ""
	@echo "=== Aegis Portal (namespace: app) ==="
	@kubectl -n app get rollout,pods,svc,ingress -o wide 2>/dev/null || true
	@echo ""
	@echo "=== NovaStore E-Commerce (namespace: shop) ==="
	@kubectl -n shop get rollout,pods,hpa,svc,ingress,analysisrun -o wide 2>/dev/null || true

shop-status: ## Показать статус только клиентского магазина NovaStore (namespace: shop)
	@kubectl -n shop get rollout,pods,hpa,pdb,netpol,svc,ingress,analysisrun -o wide 2>/dev/null || true

obs-apply: ## Применить алерты Prometheus, дашборд Grafana и расписание бэкапов Velero
	kubectl apply -f monitoring/prometheus-rules.yaml
	kubectl apply -f monitoring/traefik-podmonitor.yaml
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

portal-urls: ## Показать прямые Ingress-адреса, логины и пароль ArgoCD
	@echo "=============================================================="
	@echo " Aegis Platform & NovaStore — Ссылки и доступы"
	@echo "=============================================================="
	@echo "  NovaStore (Магазин): http://shop.aegis.localhost:8080   (без пароля)"
	@echo "  Aegis Portal (IDP):  http://aegis.localhost:8080        (просмотр без пароля, вход: $$(sed -n 's/^portal_admin_password = "\(.*\)"/\1/p' infra/terraform.tfvars))"
	@echo "  Prometheus:          http://prometheus.aegis.localhost:8080"
	@echo "  Grafana:             http://grafana.aegis.localhost:8080 (admin / $$(sed -n 's/^grafana_admin_password = "\(.*\)"/\1/p' infra/terraform.tfvars))"
	@echo "  MinIO (S3):          http://s3.aegis.localhost:9001      (aegisadmin / $$(sed -n 's/^minio_root_password = "\(.*\)"/\1/p' infra/terraform.tfvars))"
	@ARGOCD_PASS=$$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' 2>/dev/null | base64 -d 2>/dev/null || echo "<cluster not running>"); \
	echo "  ArgoCD:              http://argocd.aegis.localhost:8080  (admin / $$ARGOCD_PASS)"
	@echo "=============================================================="
