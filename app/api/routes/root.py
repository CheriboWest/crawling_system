from fastapi import APIRouter, Depends

from app import __version__
from app.core.config import Settings, get_settings
from app.schemas.health import ServiceInfo

router = APIRouter(tags=["meta"])


@router.get("/", response_model=ServiceInfo)
def root(settings: Settings = Depends(get_settings)) -> ServiceInfo:
    return ServiceInfo(
        name=settings.app_name,
        version=__version__,
        environment=settings.app_env.value,
        docs_url=None if settings.is_production else "/docs",
    )
