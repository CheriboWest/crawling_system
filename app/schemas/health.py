from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ServiceInfo(BaseModel):
    name: str
    version: str
    environment: str
    docs_url: str | None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str
    uptime_seconds: float


class DatabaseHealthResponse(BaseModel):
    status: Literal["ok", "error"]
    database: Literal["connected", "unavailable", "not_configured"]
    latency_ms: float | None = None
    server_version: str | None = None
    error: str | None = None
