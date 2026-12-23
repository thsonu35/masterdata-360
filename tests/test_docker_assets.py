"""Guard rails for the Docker stack.

These tests parse the deployment files as text/YAML so a broken
Dockerfile, compose file or init script is caught in CI instead of
on the first ``docker compose up``.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def test_dockerfile_runs_as_non_root_with_healthcheck():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "USER appuser" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "/health" in dockerfile
    # Dependencies are installed before the source is copied so code
    # changes reuse the dependency layer.
    assert dockerfile.index("requirements.txt") < dockerfile.index("COPY app")


def test_dockerignore_keeps_secrets_and_local_state_out():
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".env" in ignored
    assert ".git" in ignored
    assert "tests" in ignored


def test_compose_wires_api_to_healthy_database():
    services = _compose()["services"]
    api, db = services["api"], services["db"]

    assert api["depends_on"]["db"]["condition"] == "service_healthy"
    assert api["environment"]["DATABASE_HOST"] == "db"
    # API keys pass through from .env so the stack can run with
    # authentication enabled without editing the compose file.
    assert "API_KEYS" in api["environment"]
    assert "pg_isready" in str(db["healthcheck"]["test"])


def test_compose_healthchecks_and_restart_policies():
    services = _compose()["services"]
    for service in services.values():
        assert service["restart"] == "unless-stopped"

    api_health = services["api"]["healthcheck"]
    assert "/health" in str(api_health["test"])
    assert api_health["retries"] >= 3


def test_compose_initialises_staging_schema():
    db = _compose()["services"]["db"]
    mounts = [str(v) for v in db["volumes"]]
    assert any("db/init.sql" in m and "docker-entrypoint-initdb.d" in m
               for m in mounts)
    assert any(m.startswith("pgdata:") for m in mounts)


def test_init_sql_is_idempotent_and_matches_the_model():
    sql = (ROOT / "db" / "init.sql").read_text()
    assert "CREATE SCHEMA IF NOT EXISTS mdm_staging" in sql
    assert "CREATE TABLE IF NOT EXISTS mdm_staging.customer_ingestion" in sql
    # Constraint names the repository code relies on.
    assert "uq_customer_source_record" in sql
    assert "chk_quality_status" in sql
    assert "chk_processing_status" in sql
    assert sql.count("CREATE INDEX IF NOT EXISTS") == 3
