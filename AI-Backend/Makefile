PY=.venv/bin/python
export PYTHONPATH=src
.PHONY: setup doctor up down bootstrap verify test-unit test-integration test-e2e verify-offline-stack smoke-ollama
setup:
	@sh scripts/setup.sh
doctor bootstrap: setup
	@$(PY) scripts/local.py $@
down:
	@$(PY) scripts/local.py down
test-unit test-integration test-e2e: db-test
	@$(PY) -m pytest -q tests/$(subst test-,,$@)
verify: db-test
	@.venv/bin/ruff check src tests scripts
	@.venv/bin/ruff format --check src tests scripts
	@.venv/bin/mypy --follow-imports=skip src
	@$(PY) -m pytest -q --tb=short tests --cov=clinical --cov-branch --cov-report=term-missing --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml --cov-report=html:reports/html --junitxml=reports/junit.xml
	@$(PY) scripts/gate.py
verify-offline-stack: db-test
smoke-ollama: migrate
verify-offline-stack smoke-ollama:
	@if test -z "$(LAB_TEST_PORT)"; then $(MAKE) -C ../local-llm-gateway testdb; fi
	@if test "$@" = smoke-ollama; then cd ../local-llm-gateway && .venv/bin/python scripts/doctor.py fast; fi
	@$(PY) -u scripts/stack.py $(if $(filter smoke-ollama,$@),ollama,offline)

.PHONY: db-test migrate test-store inspect demo
db-test: setup
	@$(PY) scripts/results.py offline offline
migrate: setup
	@$(PY) scripts/results.py offline ollama
up: migrate
	@$(PY) scripts/local.py up
demo: db-test
	@LLM_EXPECTED_GATEWAY_MODE=offline LLM_GATEWAY_BASE_URL=http://127.0.0.1:18000/v1 BACKEND_PORT=18001 $(PY) scripts/local.py up
test-store: db-test
	@$(PY) -m pytest -q tests/integration/test_store.py
inspect:
	@$(PY) scripts/results.py inspect "$${LLM_EXPECTED_GATEWAY_MODE:-offline}" "$(OP)"
