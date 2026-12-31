#!/bin/sh
set -eu
. ./.env
mkdir -p reports
export CLIENT_A_KEY RUN_LIVE=ollama
.venv/bin/python -m pytest tests/live -m live -q --junitxml=reports/live.xml
