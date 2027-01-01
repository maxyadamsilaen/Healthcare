PY=.venv/bin/python
verify test-store verify-offline-stack test-unit test-integration test-e2e: export RESULTS_PORT ?= 55439
ifneq (,$(findstring --offline,$(BENCH_ARGS)))
benchmark-local: export RESULTS_PORT ?= 55439
endif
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
	@if test -z "$(LAB_TEST_PORT)"; then sh scripts/lab-db.sh; fi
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
	@$(PY) -m pytest -q tests/integration/test_store.py tests/integration/test_operations.py
inspect:
	@$(PY) scripts/results.py inspect "$${LLM_EXPECTED_GATEWAY_MODE:-offline}" "$(OP)"

.PHONY: verify-quality benchmark-local
verify-quality: setup
	@$(PY) -m pytest -q tests/unit/test_quality.py --tb=short
benchmark-local: $(if $(findstring --offline,$(BENCH_ARGS)),db-test,migrate)
	@if test -z "$(LAB_TEST_PORT)"; then sh scripts/lab-db.sh; fi
	@$(PY) -u scripts/benchmark.py $(BENCH_ARGS)
