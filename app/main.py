"""FastAPI application factory and ASGI entrypoint (``app.main:app``)."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.api.router import api_router
from app.core.config import ConfigurationError, Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import check_configured_database, get_engine

logger = logging.getLogger("app")


def _lifespan(settings: Settings) -> Callable[[FastAPI], AsyncIterator[None]]:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "application starting",
            extra={
                "event": "app.startup",
                "app_name": settings.app_name,
                "version": __version__,
                "environment": settings.app_env.value,
                "database_url": settings.safe_database_url(),
            },
        )
        if settings.database_configured:
            # Report connectivity at startup, but keep serving if the database is
            # temporarily down: /health/database exposes the state and the pool
            # reconnects automatically once MySQL is reachable again.
            result = await run_in_threadpool(check_configured_database)
            if result.ok:
                logger.info(
                    "database connection verified",
                    extra={
                        "event": "db.connected",
                        "latency_ms": result.latency_ms,
                        "server_version": result.server_version,
                    },
                )
            else:
                logger.error(
                    "database unavailable at startup",
                    extra={"event": "db.unavailable", "error": result.error},
                )
        else:
            logger.warning(
                "DATABASE_URL not configured; database features are unavailable",
                extra={"event": "db.not_configured"},
            )
        try:
            yield
        finally:
            if settings.database_configured:
                get_engine().dispose()
            logger.info("application stopped", extra={"event": "app.shutdown"})

    return lifespan  # type: ignore[return-value]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        lifespan=_lifespan(settings),
        # Interactive docs are disabled in production until the API has auth.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.dependency_overrides[get_settings] = lambda: settings

    @app.middleware("http")
    async def request_logging(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "unhandled exception",
                extra={
                    "event": "http.unhandled_exception",
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                },
            )
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": "Internal server error", "request_id": request_id},
            )
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "request handled",
            extra={
                "event": "http.request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    @app.exception_handler(ConfigurationError)
    async def configuration_error_handler(_: Request, exc: ConfigurationError) -> JSONResponse:
        logger.error("configuration error", extra={"event": "app.config_error", "error": str(exc)})
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Service is not fully configured"},
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_error_handler(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error(
            "database error",
            extra={
                "event": "db.error",
                "error_type": type(exc).__name__,
                "detail": str(getattr(exc, "orig", exc)),
            },
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Database unavailable"},
        )

    app.include_router(api_router)
    return app


def _create_default_app() -> FastAPI:
    try:
        return create_app()
    except ConfigurationError as exc:
        # Fail fast with a clear, credential-free message.
        logging.basicConfig(level=logging.ERROR)
        logger.critical(str(exc), extra={"event": "app.config_invalid"})
        raise SystemExit(f"Startup aborted: {exc}") from None


app = _create_default_app()
