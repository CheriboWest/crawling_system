"""Top-level API router.

Unversioned operational endpoints (``/``, ``/health``) live at the root;
domain endpoints are mounted under ``/api/v1`` so future modules
(competitions, crawl runs, ...) can be added as separate route files.
"""

from fastapi import APIRouter

from app.api.routes import health, root, sources

API_V1_PREFIX = "/api/v1"

api_router = APIRouter()
api_router.include_router(root.router)
api_router.include_router(health.router)

v1_router = APIRouter(prefix=API_V1_PREFIX)
v1_router.include_router(sources.router)
api_router.include_router(v1_router)
