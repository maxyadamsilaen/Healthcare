#!/bin/sh
set -eu
export PYTHONPATH=src:.
exec .venv/bin/python scripts/doctor.py serve
