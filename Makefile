.PHONY: help check-tools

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
