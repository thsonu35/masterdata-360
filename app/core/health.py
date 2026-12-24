"""Liveness vs readiness probes.

The two questions an orchestrator asks are different:

* **Liveness** -- "is the process up?"  If this fails, restart the
  container.  It must not depend on the database: restarting the API
  does not fix a dead database, and a liveness probe that checks the
  database turns a database outage into a restart loop.
* **Readiness** -- "can this instance serve traffic right now?"  If
  this fails, take the instance out of rotation but leave it running
  so it can recover when its dependencies come back.

This module implements the readiness side: one cheap probe per
dependency, reported individually so an operator can see *which*
dependency is down instead of a single opaque "unhealthy".
"""

import time

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


def check_database(engine) -> dict:
    """Probe the database with a trivial query.

    Returns a component report with the probe latency.  On failure
    only the exception *class name* is reported: the exception text
    can contain the host, user and database name from the connection
    string, and readiness endpoints are usually reachable without
    authentication.
    """
    started = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        return {
            "status": "down",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": type(exc).__name__,
        }
    return {
        "status": "up",
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def readiness(engine) -> tuple[bool, dict]:
    """Run every dependency probe and summarise readiness.

    Returns ``(ready, report)`` where ``ready`` is True only when
    every component is up.  The caller maps that to HTTP 200/503 so
    load balancers and container healthchecks can act on the status
    code alone, while humans get the per-component breakdown.
    """
    checks = {"database": check_database(engine)}
    ready = all(check["status"] == "up" for check in checks.values())
    report = {
        "status": "ready" if ready else "not_ready",
        "checks": checks,
    }
    return ready, report
