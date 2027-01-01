#!/bin/sh
set -eu
port=${LAB_TEST_PORT:-55452}
. "./.run/audit-$port.env"
export TEST_DSN="postgres://gateway_runtime:$TEST_RUNTIME@127.0.0.1:$port/gateway_test?sslmode=disable"
exec env -i PATH="$PATH" HOME="$HOME" TEST_DSN="$TEST_DSN" .venv/bin/python -m pytest -q --tb=short "$@"
