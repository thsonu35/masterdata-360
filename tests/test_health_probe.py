"""Readiness probe logic, exercised with fake engines (no database)."""

from sqlalchemy.exc import OperationalError

from app.core.health import check_database, readiness


class _FakeConnection:
    def __init__(self, engine):
        self._engine = engine

    def __enter__(self):
        if self._engine.fail_on_connect:
            raise OperationalError("SELECT 1", {}, Exception("boom"))
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement):
        self._engine.statements.append(str(statement))
        if self._engine.fail_on_execute:
            raise OperationalError("SELECT 1", {}, Exception("boom"))


class _FakeEngine:
    def __init__(self, fail_on_connect=False, fail_on_execute=False):
        self.fail_on_connect = fail_on_connect
        self.fail_on_execute = fail_on_execute
        self.statements = []

    def connect(self):
        return _FakeConnection(self)


def test_check_database_reports_up_with_latency():
    engine = _FakeEngine()
    report = check_database(engine)
    assert report["status"] == "up"
    assert report["latency_ms"] >= 0
    assert "error" not in report
    # The probe is a trivial query, not a table scan.
    assert engine.statements == ["SELECT 1"]


def test_check_database_reports_down_without_leaking_details():
    report = check_database(_FakeEngine(fail_on_connect=True))
    assert report["status"] == "down"
    # Only the exception class is exposed: the message can carry the
    # host/user/database from the connection string.
    assert report["error"] == "OperationalError"
    assert "boom" not in str(report)


def test_check_database_query_failure_is_down():
    report = check_database(_FakeEngine(fail_on_execute=True))
    assert report["status"] == "down"


def test_readiness_ready_when_database_up():
    ready, report = readiness(_FakeEngine())
    assert ready is True
    assert report["status"] == "ready"
    assert report["checks"]["database"]["status"] == "up"


def test_readiness_not_ready_when_database_down():
    ready, report = readiness(_FakeEngine(fail_on_connect=True))
    assert ready is False
    assert report["status"] == "not_ready"
    assert report["checks"]["database"]["status"] == "down"
