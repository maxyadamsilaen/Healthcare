PY=.venv/bin/python
export PYTHONPATH=src
.PHONY: setup doctor up down bootstrap verify test-unit test-integration test-e2e verify-offline-stack smoke-ollama
setup:
	@sh scripts/setup.sh
doctor up bootstrap: setup
	@$(PY) scripts/local.py $@
down:
	@$(PY) scripts/local.py down
test-unit test-integration test-e2e: setup
	@$(PY) -m pytest -q tests/$(subst test-,,$@)
verify: setup
	@.venv/bin/ruff check src tests scripts
	@.venv/bin/ruff format --check src tests scripts
	@.venv/bin/mypy --follow-imports=skip src
	@$(PY) -m pytest -q --tb=short tests --cov=clinical --cov-branch --cov-report=term-missing --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml --cov-report=html:reports/html --junitxml=reports/junit.xml
	@$(PY) scripts/gate.py
verify-offline-stack smoke-ollama: setup
	@$(MAKE) -C ../local-llm-gateway testdb
	@if test "$@" = smoke-ollama; then cd ../local-llm-gateway && .venv/bin/python scripts/doctor.py fast; fi
	@$(PY) -u scripts/stack.py $(if $(filter smoke-ollama,$@),ollama,offline)
