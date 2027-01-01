PYTHON ?= $(shell command -v python3.11 || command -v python3)
PY = .venv/bin/python
.PHONY: setup demo evaluate test

setup:
	$(PYTHON) -m venv .venv
	$(PY) -m pip install --disable-pip-version-check 'pydantic==2.14.4'

demo:
	$(PY) demo.py

evaluate:
	$(PY) evaluate.py output/results.json

test:
	$(PY) -m unittest -v test_clinic
