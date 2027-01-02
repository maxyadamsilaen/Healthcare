PYTHON ?= python3
PY = .venv/bin/python
.PHONY: setup demo demo-live test evaluate
setup:
	$(PYTHON) -m venv .venv
	$(PY) -m pip install --disable-pip-version-check -r requirements.txt

demo:
	$(PY) main.py

demo-live:
	$(PY) main.py --live

test:
	$(PY) -m unittest -v

evaluate:
	$(PY) evaluate.py output/mock/results.json
