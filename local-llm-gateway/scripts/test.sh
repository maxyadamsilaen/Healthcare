#!/bin/sh
set -eu
. ./.env
export TEST_DSN="postgres://gateway_runtime:$TEST_RUNTIME@127.0.0.1:55433/gateway_test?sslmode=disable"
.venv/bin/python -m pytest -q --tb=short "$@"
