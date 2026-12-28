# Continuous integration

Every push to `main` and every pull request should run the same checks a
developer runs locally, so "works on my machine" is never the merge bar.

## The checks

| Check | Command | What it guards |
| --- | --- | --- |
| Lint | `make lint` | Ruff rules `E, F, I, UP, B, SIM` over `app/`, `tests/`, `migrations/` |
| Format | `make format-check` | `ruff format` layout, so diffs stay about logic |
| Tests | `make test` | Full pytest suite, no database needed |
| Coverage | `make coverage` | Branch coverage over `app/`, floor 90% |

`make check` runs lint + tests, the fast pre-push gate. Configuration for
ruff and coverage lives in `pyproject.toml`; the tools themselves are
pinned in `requirements-dev.txt`. `tests/test_dev_tooling_config.py` pins
this setup so a check cannot be dropped by accident.

## Coverage floor

Baseline when the floor was set (2026-12-27): 93.5% branch coverage.
The floor is 90% — close enough that deleting tests for a module fails
CI, loose enough that one uncovered line does not. Raise it as coverage
grows; never lower it to make a red build green. The manual
`app/database/test_connection.py` script is omitted from measurement.

## GitHub Actions workflow

The workflow caches pip downloads keyed on the requirements files
(`actions/setup-python` with `cache: pip`), installs
`requirements-dev.txt`, then runs lint, format check, and the test suite
with coverage, uploading `coverage.xml` as a build artifact.

> **Maintainer action needed:** the workflow file itself
> (`.github/workflows/ci.yml`) must be added by the repository owner.
> The automation that pushes the daily commits does not hold GitHub's
> Workflows permission, so it cannot create or update files under
> `.github/workflows/`. Until that file lands, run `make check` locally
> before pushing.

Workflow contents:

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
          cache-dependency-path: |
            requirements.txt
            requirements-dev.txt

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements-dev.txt

      - name: Lint
        run: python -m ruff check app tests migrations

      - name: Format check
        run: python -m ruff format --check app tests migrations

      - name: Run tests with coverage
        run: python -m pytest -q --cov --cov-report=term --cov-report=xml

      - name: Upload coverage report
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: coverage-xml
          path: coverage.xml
          if-no-files-found: ignore
```
