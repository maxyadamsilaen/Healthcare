SHELL=/bin/sh
PY=.venv/bin/python
.DEFAULT_GOAL := doctor
.PHONY: bootstrap doctor up test-unit test-integration test-e2e verify testdb migrate
bootstrap:
	@sh scripts/install.sh
doctor: bootstrap
	@PYTHONPATH=src $(PY) scripts/doctor.py
migrate: bootstrap
	@sh scripts/db.sh
up: migrate
	@sh scripts/service.sh
test-unit: bootstrap
	@$(PY) -m pytest tests/unit -q
testdb: bootstrap
	@sh scripts/test-db.sh
test-integration: testdb
	@sh scripts/test.sh tests/integration tests/contract
test-e2e: testdb
	@sh scripts/test.sh tests/e2e
verify: testdb
	@mkdir -p reports
	@.venv/bin/ruff check src tests examples scripts
	@.venv/bin/ruff format --check src tests examples scripts
	@.venv/bin/mypy --follow-imports=skip src
	@sh scripts/test.sh tests/unit tests/contract tests/integration tests/e2e --cov=gateway --cov-branch --cov-report=term-missing --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml --cov-report=html:reports/html --junitxml=reports/junit.xml
	@$(PY) scripts/gate.py
