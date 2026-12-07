"""Read-only view of the source registry.

Write operations are intentionally not exposed over HTTP until the API has
authentication; use ``scripts/manage_sources.py`` instead.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.enums import SourceType, TrustLevel
from app.schemas.source import SourceRead
from app.services.source_registry import SourceRegistry

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourceRead])
def list_sources(
    active_only: bool = Query(default=False),
    source_type: SourceType | None = Query(default=None),
    min_trust: TrustLevel | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[SourceRead]:
    sources = SourceRegistry(db).list(
        active_only=active_only, source_type=source_type, min_trust=min_trust
    )
    return [SourceRead.model_validate(s) for s in sources]
