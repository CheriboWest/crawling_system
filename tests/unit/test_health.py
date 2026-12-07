import logging

import pytest
from fastapi.testclient import TestClient

from app.api.routes.health import get_database_health_checker
from app.db.session import DatabaseHealth
from app.main import create_app
from tests.conftest import make_settings

DB_URL = "mysql://u:pw@127.0.0.1:1/test_db"


def _client(settings, checker=None) -> TestClient:
    app = create_app(settings)
    if checker is not None:
        app.dependency_overrides[get_database_health_checker] = lambda: checker
    return TestClient(app)


def test_root_reports_service_info():
    with _client(make_settings(app_name="CDA")) as client:
        response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "CDA"
    assert body["environment"] == "test"
    assert body["docs_url"] == "/docs"
    assert response.headers["X-Request-ID"]


def test_health_is_ok_without_database():
    with _client(make_settings()) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["uptime_seconds"] >= 0


def test_database_health_not_configured_returns_503():
    with _client(make_settings()) as client:
        response = client.get("/health/database")
    assert response.status_code == 503
    assert response.json()["database"] == "not_configured"


def test_database_health_ok(monkeypatch):
    healthy = DatabaseHealth(ok=True, latency_ms=1.5, server_version="8.4.0")
    # Startup check uses the configured engine; stub it to avoid a real connection.
    monkeypatch.setattr("app.main.check_configured_database", lambda: healthy)
    monkeypatch.setattr("app.main.get_engine", lambda: _DummyEngine())
    with _client(make_settings(database_url=DB_URL), checker=lambda: healthy) as client:
        response = client.get("/health/database")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "connected",
        "latency_ms": 1.5,
        "server_version": "8.4.0",
        "error": None,
    }


def test_database_health_failure_returns_503(monkeypatch):
    failing = DatabaseHealth(
        ok=False, error="OperationalError: database unreachable or query failed"
    )
    monkeypatch.setattr("app.main.check_configured_database", lambda: failing)
    monkeypatch.setattr("app.main.get_engine", lambda: _DummyEngine())
    with _client(make_settings(database_url=DB_URL), checker=lambda: failing) as client:
        response = client.get("/health/database")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["database"] == "unavailable"
    assert "pw" not in body["error"]


def test_database_health_uses_real_check_against_unreachable_server(monkeypatch):
    """No mocks on the check itself: port 1 refuses connections, so it must fail."""
    from app.db import session as db_session

    settings = make_settings(database_url=DB_URL, db_connect_timeout_seconds=2)
    monkeypatch.setattr(db_session, "get_settings", lambda: settings)
    db_session.get_engine.cache_clear()
    try:
        with _client(settings) as client:
            response = client.get("/health/database")
    finally:
        db_session.get_engine.cache_clear()
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


def test_production_hides_docs(monkeypatch):
    monkeypatch.setattr("app.main.check_configured_database", lambda: DatabaseHealth(ok=True))
    monkeypatch.setattr("app.main.get_engine", lambda: _DummyEngine())
    settings = make_settings(
        app_env="production", database_url=DB_URL, crawl_user_agent="CDA/1.0 (+https://x.org)"
    )
    with _client(settings) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/").json()["docs_url"] is None


def test_unhandled_exception_returns_500_and_is_logged(caplog):
    app = create_app(make_settings())

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("kaboom")

    with caplog.at_level(logging.ERROR), TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")
    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert any(getattr(r, "event", None) == "http.unhandled_exception" for r in caplog.records)


def test_sources_endpoint_without_database_returns_503():
    with _client(make_settings()) as client:
        response = client.get("/api/v1/sources")
    assert response.status_code == 503


@pytest.fixture(autouse=True)
def _reset_engine_cache():
    from app.db import session as db_session

    db_session.get_engine.cache_clear()
    db_session.get_session_factory.cache_clear()
    yield
    db_session.get_engine.cache_clear()
    db_session.get_session_factory.cache_clear()


class _DummyEngine:
    def dispose(self) -> None:
        pass
