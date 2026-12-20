.PHONY: help check-tools app-venv app-lint app-test app-up app-down

REQUIRED_TOOLS := docker git python3 kubectl helm k3d tofu trivy k6 gh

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
