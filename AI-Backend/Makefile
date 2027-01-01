PY=.venv/bin/python
export PYTHONPATH=src
verify test-store verify-stack-test test-unit test-integration test-e2e: export RESULTS_PORT ?= 55453
.PHONY: setup bootstrap doctor up down test-unit test-integration test-e2e verify test-store verify-quality db-test migrate inspect verify-stack-test smoke-gemini-free benchmark-provider
setup:
	@sh scripts/setup.sh
doctor bootstrap: setup
	@$(PY) scripts/local.py $@
down:
	@$(PY) scripts/local.py down
db-test: setup
	@$(PY) scripts/results.py test test
migrate: setup
	@$(PY) scripts/results.py gemini gemini
up: migrate
	@$(PY) scripts/local.py up
inspect:
	@$(PY) scripts/results.py inspect gemini "$(OP)"
test-unit test-integration test-e2e: db-test
	@$(PY) -m pytest -q tests/$(subst test-,,$@)
verify: db-test
	@.venv/bin/ruff check src tests scripts
	@.venv/bin/ruff format --check src tests scripts
	@.venv/bin/mypy --follow-imports=skip src
	@$(PY) -m pytest -q --tb=short tests --cov=clinical --cov-branch --cov-report=term-missing --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml --cov-report=html:reports/html --junitxml=reports/junit.xml
	@$(PY) scripts/gate.py
test-store: db-test
	@$(PY) -m pytest -q tests/integration/test_store.py tests/integration/test_operations.py tests/integration/test_cloud.py
verify-quality: setup
	@$(PY) -m pytest -q tests/unit/test_quality.py --tb=short
verify-stack-test: db-test
	@$(MAKE) -C ../local-llm-gateway testdb
	@$(PY) -u scripts/stack.py test
smoke-gemini-free: export RESULTS_PORT ?= 55454
smoke-gemini-free: setup
	@$(MAKE) -C ../local-llm-gateway bootstrap
	@test "$$RESULTS_PORT" -ge 55442
	@cd ../local-llm-gateway && PYTHONPATH=src .venv/bin/python scripts/doctor.py smoke
	@$(MAKE) migrate
	@$(MAKE) -C ../local-llm-gateway testdb
	@$(PY) -u scripts/stack.py gemini
benchmark-provider:
	@$(PY) scripts/benchmark.py
