"""Guard the lint/coverage setup so CI checks cannot silently disappear.

These tests pin the contract docs/ci.md describes: ruff rules selected,
coverage measured over app/ with a floor, dev tools pinned, and Makefile
targets present. They read config files only; they do not run the tools.
"""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _pyproject():
    with open(ROOT / "pyproject.toml", "rb") as fh:
        return tomllib.load(fh)


def test_ruff_targets_the_docker_python():
    ruff = _pyproject()["tool"]["ruff"]
    assert ruff["target-version"] == "py312"
    assert "FROM python:3.12" in (ROOT / "Dockerfile").read_text()


def test_ruff_selects_the_core_rule_families():
    select = _pyproject()["tool"]["ruff"]["lint"]["select"]
    for family in ("E", "F", "I", "UP", "B"):
        assert family in select


def test_fastapi_depends_idiom_is_the_only_b008_exemption():
    ignores = _pyproject()["tool"]["ruff"]["lint"]["per-file-ignores"]
    assert ignores["app/api/**/*.py"] == ["B008"]


def test_coverage_measures_app_with_a_floor():
    coverage = _pyproject()["tool"]["coverage"]
    assert coverage["run"]["source"] == ["app"]
    assert coverage["run"]["branch"] is True
    assert 0 < coverage["report"]["fail_under"] <= 100


def test_dev_requirements_pin_lint_and_coverage_tools():
    requirements = (ROOT / "requirements-dev.txt").read_text()
    assert "ruff>=" in requirements
    assert "pytest-cov>=" in requirements
    assert "pytest>=" in requirements


def test_makefile_exposes_the_ci_commands():
    makefile = (ROOT / "Makefile").read_text()
    for target in ("lint:", "format-check:", "test:", "coverage:", "check:"):
        assert target in makefile


def test_coverage_artifacts_are_gitignored():
    gitignore = (ROOT / ".gitignore").read_text()
    for artifact in (".coverage", "coverage.xml", "htmlcov/"):
        assert artifact in gitignore
