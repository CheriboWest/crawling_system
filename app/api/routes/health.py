"""Liveness and dependency health checks."""

import time
from collections.abc import Callable

from fastapi import APIRouter, Depends, Response, status
from fastapi.concurrency import run_in_threadpool

from app import __version__
from app.core.config import Settings, get_settings
from app.db.session import DatabaseHealth, check_configured_database
from app.schemas.health import DatabaseHealthResponse, HealthResponse

router = APIRouter(prefix="/health", tags=["health"])

_STARTED_AT = time.monotonic()


def get_database_health_checker() -> Callable[[], DatabaseHealth]:
    """Dependency returning the check to run; overridden in tests."""
    return check_configured_database


@router.get("", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Liveness: the process is up and serving requests. Does not touch the database."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=__version__,
        environment=settings.app_env.value,
        uptime_seconds=round(time.monotonic() - _STARTED_AT, 1),
    )


@router.get(
    "/database",
    response_model=DatabaseHealthResponse,
    responses={503: {"model": DatabaseHealthResponse}},
)
async def database_health(
    response: Response,
    settings: Settings = Depends(get_settings),
    checker: Callable[[], DatabaseHealth] = Depends(get_database_health_checker),
) -> DatabaseHealthResponse:
    """Readiness of the database: performs a real ``SELECT 1`` round trip."""
    if not settings.database_configured:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DatabaseHealthResponse(
            status="error", database="not_configured", error="DATABASE_URL is not configured"
        )

    result: DatabaseHealth = await run_in_threadpool(checker)
    if not result.ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return DatabaseHealthResponse(status="error", database="unavailable", error=result.error)
    return DatabaseHealthResponse(
        status="ok",
        database="connected",
        latency_ms=result.latency_ms,
        server_version=result.server_version,
    )
