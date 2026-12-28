# Developer shortcuts. CI runs the same commands; see docs/ci.md.
# Override PYTHON to use a virtualenv interpreter, e.g.
#   make test PYTHON=.venv/bin/python

PYTHON ?= python3

.PHONY: install lint format-check test coverage check

install:
	$(PYTHON) -m pip install -r requirements-dev.txt

lint:
	$(PYTHON) -m ruff check app tests migrations

format-check:
	$(PYTHON) -m ruff format --check app tests migrations

test:
	$(PYTHON) -m pytest -q

coverage:
	$(PYTHON) -m pytest -q --cov --cov-report=term --cov-report=xml

check: lint test
