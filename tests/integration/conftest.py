from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import build_engine, check_database_connection
from app.models import Base
from tests.conftest import make_settings

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def mysql_settings():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set; MySQL integration tests skipped")
    settings = make_settings(database_url=TEST_DATABASE_URL)
    database = settings.sqlalchemy_url().database or ""
    if "test" not in database.lower():
        pytest.exit(
            f"Refusing to run destructive integration tests against database {database!r}: "
            "its name must contain 'test'.",
            returncode=2,
        )
    return settings


@pytest.fixture(scope="session")
def engine(mysql_settings) -> Iterator[Engine]:
    eng = build_engine(mysql_settings)
    health = check_database_connection(eng)
    if not health.ok:
        pytest.skip(f"MySQL at TEST_DATABASE_URL unreachable: {health.error}")
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
