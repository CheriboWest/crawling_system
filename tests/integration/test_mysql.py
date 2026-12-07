"""Integration tests against a real MySQL 8 server."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.crawling.http_client import HttpFetcher
from app.crawling.types import CrawlResult, CrawlTarget, FetchError
from app.db.session import check_database_connection
from app.models import Competition, CompetitionEvidence, CrawlRun, Source
from app.models.enums import CrawlRunStatus, CrawlRunType, EvidenceType, SourceType, TrustLevel
from app.schemas.source import SourceCreate
from app.services.crawl_runs import execute_crawl
from app.services.source_registry import (
    SourceAlreadyExistsError,
    SourceRegistry,
    to_crawl_target,
)

pytestmark = pytest.mark.integration


def _source(registry: SourceRegistry, url: str, **kw) -> Source:
    data = {"name": "Nguồn thử nghiệm", "base_url": url, "source_type": SourceType.UNIVERSITY}
    data.update(kw)
    return registry.register(SourceCreate(**data))


def test_health_check_against_mysql(engine):
    result = check_database_connection(engine)
    assert result.ok and result.server_version.startswith("8.")


def test_connection_uses_utc_and_utf8mb4(engine):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT @@session.time_zone")).scalar_one() == "+00:00"
        assert conn.execute(text("SELECT @@character_set_client")).scalar_one() == "utf8mb4"


def test_register_and_list_sources(db):
    registry = SourceRegistry(db)
    s = _source(registry, "https://uni.test/", trust_level=TrustLevel.HIGH, region="Hà Nội")
    _source(registry, "https://agg.test", source_type=SourceType.AGGREGATOR, is_active=False)

    assert s.base_url == "https://uni.test"  # trailing slash normalised
    assert s.name == "Nguồn thử nghiệm" and s.region == "Hà Nội"
    assert s.created_at is not None and s.updated_at is not None
    assert len(registry.list()) == 2
    assert [x.base_url for x in registry.list(active_only=True)] == ["https://uni.test"]
    assert len(registry.list(source_type=SourceType.AGGREGATOR)) == 1
    assert [x.id for x in registry.list(min_trust=TrustLevel.MEDIUM)] == [s.id]


def test_duplicate_source_rejected(db):
    registry = SourceRegistry(db)
    _source(registry, "https://dup.test")
    with pytest.raises(SourceAlreadyExistsError):
        _source(registry, "https://dup.test/")


def test_set_active_and_updated_at(db):
    registry = SourceRegistry(db)
    s = _source(registry, "https://toggle.test")
    db.execute(
        text("UPDATE sources SET updated_at = '2020-01-01 00:00:00' WHERE id = :id"), {"id": s.id}
    )
    db.commit()
    updated = registry.set_active(s.id, False)
    assert updated.is_active is False
    assert updated.updated_at.year > 2020  # ON UPDATE CURRENT_TIMESTAMP fired


def test_due_for_crawl(db):
    registry = SourceRegistry(db)
    never = _source(registry, "https://never.test")
    recent = _source(registry, "https://recent.test", crawl_frequency_hours=24)
    stale = _source(registry, "https://stale.test", crawl_frequency_hours=6)
    _source(registry, "https://off.test", is_active=False)
    now = datetime.now(UTC).replace(tzinfo=None)
    db.add_all(
        [
            CrawlRun(
                source_id=recent.id,
                run_type=CrawlRunType.SCHEDULED,
                status=CrawlRunStatus.SUCCEEDED,
                started_at=now - timedelta(hours=2),
            ),
            CrawlRun(
                source_id=stale.id,
                run_type=CrawlRunType.SCHEDULED,
                status=CrawlRunStatus.SUCCEEDED,
                started_at=now - timedelta(hours=7),
            ),
            # A recent *failed* run must not count as a crawl.
            CrawlRun(
                source_id=stale.id,
                run_type=CrawlRunType.SCHEDULED,
                status=CrawlRunStatus.FAILED,
                started_at=now - timedelta(minutes=5),
            ),
        ]
    )
    db.commit()
    assert {s.id for s in registry.due_for_crawl()} == {never.id, stale.id}


def test_competition_evidence_dedup_and_cascade(db):
    src = _source(SourceRegistry(db), "https://ev.test")
    comp = Competition(
        title="Cuộc thi Đổi mới Sáng tạo 2027 🚀",
        slug="cuoc-thi-doi-moi-sang-tao-2027",
        confidence_score=Decimal("0.8500"),
    )
    comp.evidence.append(
        CompetitionEvidence(
            source_id=src.id,
            page_url="https://ev.test/a",
            evidence_type=EvidenceType.HTML_PAGE,
            extracted_text="Hạn đăng ký: 31/01/2027",
            content_hash="a" * 64,
        )
    )
    db.add(comp)
    db.commit()

    db.refresh(comp)
    assert comp.title.endswith("🚀")
    assert comp.status.value == "unknown" and comp.format.value == "unknown"
    assert comp.evidence[0].extracted_text == "Hạn đăng ký: 31/01/2027"

    db.add(
        CompetitionEvidence(
            competition_id=comp.id,
            page_url="https://ev.test/b",
            evidence_type=EvidenceType.HTML_PAGE,
            content_hash="a" * 64,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    db.execute(text("DELETE FROM competitions WHERE id = :id"), {"id": comp.id})
    db.commit()
    assert db.execute(text("SELECT COUNT(*) FROM competition_evidence")).scalar_one() == 0


def test_duplicate_slug_and_score_range_enforced(db):
    db.add(Competition(title="A", slug="same"))
    db.commit()
    db.add(Competition(title="B", slug="same"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(Competition(title="C", slug="bad-score", relevance_score=Decimal("1.5")))
    with pytest.raises(Exception, match="relevance_score_range"):
        db.commit()
    db.rollback()


def test_deleting_source_keeps_history(db):
    src = _source(SourceRegistry(db), "https://gone.test")
    run = CrawlRun(source_id=src.id, run_type=CrawlRunType.MANUAL)
    db.add(run)
    db.commit()
    db.execute(text("DELETE FROM sources WHERE id = :id"), {"id": src.id})
    db.commit()
    db.refresh(run)
    assert run.source_id is None


class _Crawler:
    name = "integration-test"

    def __init__(self, paths, explode=False):
        self.paths, self.explode = paths, explode

    async def crawl(self, target: CrawlTarget, fetcher: HttpFetcher) -> CrawlResult:
        if self.explode:
            raise RuntimeError("parser exploded")
        result = CrawlResult(target=target)
        for p in self.paths:
            try:
                result.pages.append(await fetcher.fetch(target.base_url + p))
            except FetchError as exc:
                result.errors.append(exc)
        return result


def _fetcher() -> HttpFetcher:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200, text="<html>ok</html>")
        return httpx.Response(404)

    async def no_sleep(_: float) -> None:
        return None

    return HttpFetcher(
        user_agent="T/1",
        timeout_seconds=5,
        per_host_delay_seconds=0,
        respect_robots_txt=False,
        transport=httpx.MockTransport(handler),
        sleep=no_sleep,
    )


@pytest.mark.parametrize(
    ("paths", "expected_status", "pages"),
    [
        (["/ok"], CrawlRunStatus.SUCCEEDED, 1),
        (["/ok", "/missing"], CrawlRunStatus.PARTIAL, 1),
        (["/missing"], CrawlRunStatus.FAILED, 0),
    ],
)
def test_execute_crawl_records_runs(db, paths, expected_status, pages):
    target = to_crawl_target(_source(SourceRegistry(db), "https://crawl.test"))

    async def go():
        async with _fetcher() as fetcher:
            return await execute_crawl(db, _Crawler(paths), target, fetcher)

    run = asyncio.run(go())
    stored = db.get(CrawlRun, run.id)
    assert stored.status is expected_status
    assert stored.pages_fetched == pages
    assert stored.finished_at is not None and stored.started_at <= stored.finished_at
    assert (stored.error_message is None) == (expected_status is CrawlRunStatus.SUCCEEDED)


def test_execute_crawl_records_crash(db):
    target = to_crawl_target(_source(SourceRegistry(db), "https://crash.test"))

    async def go():
        async with _fetcher() as fetcher:
            return await execute_crawl(db, _Crawler([], explode=True), target, fetcher)

    with pytest.raises(RuntimeError):
        asyncio.run(go())
    run = db.query(CrawlRun).one()
    assert run.status is CrawlRunStatus.FAILED
    assert "parser exploded" in run.error_message


def test_api_against_real_database(db, mysql_settings, monkeypatch):
    from app.db import session as db_session
    from app.main import create_app

    _source(SourceRegistry(db), "https://api.test", name="API source")
    monkeypatch.setattr(db_session, "get_settings", lambda: mysql_settings)
    db_session.get_engine.cache_clear()
    db_session.get_session_factory.cache_clear()
    try:
        with TestClient(create_app(mysql_settings)) as client:
            health = client.get("/health/database")
            sources = client.get("/api/v1/sources", params={"active_only": True})
    finally:
        db_session.get_engine.cache_clear()
        db_session.get_session_factory.cache_clear()
    assert health.status_code == 200
    assert health.json()["database"] == "connected"
    assert sources.status_code == 200
    assert [s["name"] for s in sources.json()] == ["API source"]
