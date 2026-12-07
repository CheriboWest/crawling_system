"""Shared fixtures.

Unit tests never need MySQL. Integration tests (tests/integration) run only
when TEST_DATABASE_URL points at a disposable MySQL database whose name
contains "test"; they drop and recreate all tables in it.
"""

from __future__ import annotations

import os

# Make sure importing app.main during collection never picks up production
# settings from the developer's shell or .env file.
os.environ["APP_ENV"] = "test"
os.environ.pop("DATABASE_URL", None)

import pytest

from app.core.config import Settings

CONFIG_ENV_VARS = (
    "APP_NAME",
    "APP_ENV",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "API_HOST",
    "API_PORT",
    "PORT",
    "DATABASE_URL",
    "ANTHROPIC_API_KEY",
    "CLAUDE_MODEL",
    "CRAWL_REQUEST_TIMEOUT",
    "CRAWL_MAX_CONCURRENCY",
    "CRAWL_USER_AGENT",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Remove configuration variables so each test controls its own environment."""
    for name in CONFIG_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def make_settings(**overrides: object) -> Settings:
    """Settings isolated from any .env file."""
    values: dict[str, object] = {"app_env": "test", "log_format": "text"}
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]
