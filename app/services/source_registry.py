"""Source registry: the catalogue of places the agent is allowed to crawl.

Sources are added deliberately by an operator (see ``scripts/manage_sources.py``).
Nothing is seeded automatically.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crawling.types import CrawlTarget
from app.models.crawl_run import CrawlRun
from app.models.enums import CrawlRunStatus, SourceType, TrustLevel
from app.models.source import Source
from app.schemas.source import SourceCreate

logger = logging.getLogger(__name__)


class SourceAlreadyExistsError(ValueError):
    pass


class SourceNotFoundError(LookupError):
    pass


def to_crawl_target(source: Source) -> CrawlTarget:
    return CrawlTarget(
        source_id=source.id,
        name=source.name,
        base_url=source.base_url,
        source_type=source.source_type,
    )


class SourceRegistry:
    def __init__(self, session: Session) -> None:
        self._session = session

    def register(self, data: SourceCreate) -> Source:
        source = Source(
            name=data.name,
            base_url=data.normalised_base_url(),
            source_type=data.source_type,
            region=data.region,
            trust_level=data.trust_level,
            is_active=data.is_active,
            crawl_frequency_hours=data.crawl_frequency_hours,
            notes=data.notes,
        )
        self._session.add(source)
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise SourceAlreadyExistsError(
                f"a source with base_url {source.base_url!r} already exists"
            ) from exc
        self._session.refresh(source)
        logger.info(
            "source registered",
            extra={
                "event": "source.registered",
                "source_id": source.id,
                "base_url": source.base_url,
            },
        )
        return source

    def get(self, source_id: int) -> Source:
        source = self._session.get(Source, source_id)
        if source is None:
            raise SourceNotFoundError(f"source {source_id} not found")
        return source

    def list(
        self,
        *,
        active_only: bool = False,
        source_type: SourceType | None = None,
        min_trust: TrustLevel | None = None,
    ) -> list[Source]:
        stmt = select(Source).order_by(Source.id)
        if active_only:
            stmt = stmt.where(Source.is_active.is_(True))
        if source_type is not None:
            stmt = stmt.where(Source.source_type == source_type)
        if min_trust is not None:
            stmt = stmt.where(Source.trust_level.in_(_trust_at_least(min_trust)))
        return list(self._session.scalars(stmt))

    def set_active(self, source_id: int, active: bool) -> Source:
        source = self.get(source_id)
        source.is_active = active
        self._session.commit()
        self._session.refresh(source)
        logger.info(
            "source activation changed",
            extra={
                "event": "source.activation_changed",
                "source_id": source_id,
                "is_active": active,
            },
        )
        return source

    def due_for_crawl(self, now: datetime | None = None) -> list[Source]:
        """Active sources whose last successful/partial run is older than their frequency.

        Sources that have never completed a run are always due.
        """
        now = (now or datetime.now(UTC)).astimezone(UTC).replace(tzinfo=None)
        last_ok = (
            select(CrawlRun.source_id, func.max(CrawlRun.started_at).label("last_started"))
            .where(CrawlRun.status.in_([CrawlRunStatus.SUCCEEDED, CrawlRunStatus.PARTIAL]))
            .group_by(CrawlRun.source_id)
            .subquery()
        )
        rows = self._session.execute(
            select(Source, last_ok.c.last_started)
            .outerjoin(last_ok, last_ok.c.source_id == Source.id)
            .where(Source.is_active.is_(True))
            .order_by(Source.id)
        ).all()
        return [
            source
            for source, last_started in rows
            if last_started is None
            or now - last_started >= timedelta(hours=source.crawl_frequency_hours)
        ]


_TRUST_ORDER = [TrustLevel.UNVERIFIED, TrustLevel.LOW, TrustLevel.MEDIUM, TrustLevel.HIGH]


def _trust_at_least(level: TrustLevel) -> list[TrustLevel]:
    return _TRUST_ORDER[_TRUST_ORDER.index(level) :]
