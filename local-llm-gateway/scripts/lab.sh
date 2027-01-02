#!/bin/sh
set -eu
case "$1" in test|gemini|configured) ;; *) exit 1;; esac
port=${LAB_TEST_PORT:-55452}
case "$port" in 55[4-9][0-9][0-9]) ;; *) exit 1;; esac
. "./.run/audit-$port.env"
export TEST_DSN="postgres://gateway_runtime:$TEST_RUNTIME@127.0.0.1:$port/gateway_test?sslmode=disable"
export PYTHONPATH=src:.
exec .venv/bin/python -m tests.fixtures.lab "$1"
