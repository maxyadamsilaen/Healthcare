SHELL=/bin/sh
PY=.venv/bin/python
RUN=set -a; . ./.env; set +a; $(PY) examples/client.py
export TRACE_ID CLIENT
.DEFAULT_GOAL := demo
.PHONY: bootstrap doctor demo compare demo-clients trace demo-ollama demo-concurrency demo-failover test-unit test-integration test-e2e verify down testdb
bootstrap:
	@sh scripts/install.sh
doctor:
	@python3 scripts/doctor.py
demo: bootstrap
	@sh scripts/db.sh db
	@sh scripts/service.sh offline
	@$(RUN) demo
compare trace:
	@$(RUN) $@
demo-clients:
	@$(RUN) clients
.PHONY: serve-ollama-fast
serve-ollama-fast: bootstrap
	@$(PY) scripts/doctor.py fast
	@sh scripts/db.sh db
	@PROFILE=fast sh scripts/service.sh ollama
demo-ollama: bootstrap
	@$(PY) scripts/doctor.py ollama
	@sh scripts/db.sh db
	@sh scripts/service.sh ollama
	@$(RUN) ollama
test-unit:
	@sh scripts/install.sh unit
	@$(PY) -m pytest tests/unit -q
testdb: bootstrap
	@sh scripts/db.sh testdb
test-integration: testdb
	@sh scripts/test.sh tests/integration tests/contract
test-e2e: testdb
	@sh scripts/test.sh tests/e2e
demo-concurrency demo-failover: testdb
	@sh scripts/test.sh -s tests/e2e/test_experiments.py::test_$(subst demo-,,$@)
verify: bootstrap
	@mkdir -p reports
	@.venv/bin/ruff check src tests examples scripts
	@.venv/bin/ruff format --check src tests examples scripts
	@.venv/bin/mypy --follow-imports=skip src
	@sh scripts/reset-test.sh
	@sh scripts/test.sh tests/unit tests/contract tests/integration tests/e2e --cov=gateway --cov-branch --cov-report=term-missing --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml --cov-report=html:reports/html --junitxml=reports/junit.xml
	@$(PY) scripts/gate.py
down:
	@sh scripts/service.sh down
	@docker compose --profile tests stop db testdb
.PHONY: test-live
test-live:
	@sh scripts/live.sh
.PHONY: serve-test-offline stop-test-offline
serve-test-offline: testdb
	@ISOLATED_LAB=1 sh scripts/service.sh offline
stop-test-offline:
	@ISOLATED_LAB=1 sh scripts/service.sh down
