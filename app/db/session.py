"""Engine, session factory, FastAPI dependency and connectivity check."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import ConfigurationError, Settings, get_settings

logger = logging.getLogger(__name__)


def build_engine(settings: Settings) -> Engine:
    """Create a pooled MySQL engine. Does not open a connection."""
    return create_engine(
        settings.sqlalchemy_url(),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        # Recycle before MySQL/proxies drop idle connections.
        pool_recycle=settings.db_pool_recycle_seconds,
        # Validate connections on checkout so stale ones are replaced transparently.
        pool_pre_ping=True,
        # Never echo SQL with bound parameters to logs.
        echo=False,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_seconds,
            # Store and compare all DATETIME values as UTC.
            "init_command": "SET time_zone = '+00:00'",
        },
    )


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    engine = build_engine(settings)
    logger.info(
        "database engine created",
        extra={"event": "db.engine_created", "database_url": settings.safe_database_url()},
    )
    return engine


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a session that is always closed.

    Routes commit explicitly; any exception rolls the transaction back.
    """
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@dataclass(frozen=True)
class DatabaseHealth:
    ok: bool
    latency_ms: float | None = None
    server_version: str | None = None
    error: str | None = None


def check_database_connection(engine: Engine) -> DatabaseHealth:
    """Run a real round-trip query against the database.

    The returned ``error`` is a short, credential-free description suitable
    for API responses; full details go to the log (with URLs redacted).
    """
    started = time.perf_counter()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).scalar_one()
            version = None
            if engine.dialect.name == "mysql":
                version = conn.execute(text("SELECT VERSION()")).scalar_one()
    except SQLAlchemyError as exc:
        logger.error(
            "database health check failed",
            extra={
                "event": "db.health_failed",
                "error_type": type(exc).__name__,
                "detail": str(getattr(exc, "orig", exc)),
            },
        )
        return DatabaseHealth(
            ok=False, error=f"{type(exc).__name__}: database unreachable or query failed"
        )
    latency = round((time.perf_counter() - started) * 1000, 2)
    return DatabaseHealth(ok=True, latency_ms=latency, server_version=version)


def check_configured_database() -> DatabaseHealth:
    """Health check using the application's configured engine."""
    try:
        engine = get_engine()
    except ConfigurationError as exc:
        return DatabaseHealth(ok=False, error=str(exc))
    return check_database_connection(engine)
