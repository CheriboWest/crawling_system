import logging

import pytest
from sqlalchemy import create_engine

from app.core.config import ConfigurationError
from app.db.session import build_engine, check_database_connection, get_db
from tests.conftest import make_settings

PASSWORD = "Sup3rS3cret"


def test_build_engine_uses_pymysql_and_pool_settings():
    settings = make_settings(
        database_url=f"mysql://cda:{PASSWORD}@db.example:3306/cda",
        db_pool_size=3,
        db_max_overflow=2,
        db_pool_recycle_seconds=120,
    )
    engine = build_engine(settings)  # lazy: no connection is opened
    try:
        assert engine.dialect.name == "mysql"
        assert engine.dialect.driver == "pymysql"
        assert engine.pool.size() == 3
        assert engine.pool._max_overflow == 2
        assert engine.pool._recycle == 120
        assert engine.pool._pre_ping is True
        assert engine.url.query["charset"] == "utf8mb4"
        assert PASSWORD not in repr(engine)
    finally:
        engine.dispose()


def test_build_engine_requires_configuration():
    with pytest.raises(ConfigurationError):
        build_engine(make_settings())


def test_check_database_connection_success():
    engine = create_engine("sqlite://")
    result = check_database_connection(engine)
    assert result.ok is True
    assert result.latency_ms is not None and result.latency_ms >= 0
    assert result.error is None


def test_check_database_connection_failure_hides_credentials(caplog):
    settings = make_settings(
        database_url=f"mysql://cda:{PASSWORD}@127.0.0.1:1/cda", db_connect_timeout_seconds=2
    )
    engine = build_engine(settings)
    with caplog.at_level(logging.ERROR):
        result = check_database_connection(engine)
    engine.dispose()
    assert result.ok is False
    assert result.error.startswith("OperationalError")
    assert PASSWORD not in result.error
    assert all(
        PASSWORD not in r.getMessage() and PASSWORD not in str(vars(r)) for r in caplog.records
    )


def test_get_db_closes_and_rolls_back(monkeypatch):
    events: list[str] = []

    class FakeSession:
        def rollback(self) -> None:
            events.append("rollback")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr("app.db.session.get_session_factory", lambda: FakeSession)

    gen = get_db()
    next(gen)
    with pytest.raises(ValueError):
        gen.throw(ValueError("boom"))
    assert events == ["rollback", "close"]

    events.clear()
    gen = get_db()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert events == ["close"]
