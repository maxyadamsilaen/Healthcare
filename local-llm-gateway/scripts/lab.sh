#!/bin/sh
set -eu
test "$1" = offline || test "$1" = ollama
test -n "$LAB_KEY"
. ./.env
export CLIENT_A_KEY="$LAB_KEY" CLIENT_B_KEY="b-$LAB_KEY"
export TEST_DSN="postgres://gateway_runtime:$TEST_RUNTIME@127.0.0.1:${LAB_TEST_PORT:-55433}/gateway_test?sslmode=disable"
export PYTHONPATH=src:.
exec .venv/bin/python -m tests.fixtures.lab "$1"
