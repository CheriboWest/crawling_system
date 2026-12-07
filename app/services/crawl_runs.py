"""Execute a crawler and record the run in ``crawl_runs``.

This is execution bookkeeping only: it does not extract or store
competitions (that arrives with the extraction phase).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.crawling.base import Crawler
from app.crawling.http_client import HttpFetcher
from app.crawling.types import CrawlResult, CrawlTarget
from app.models.crawl_run import CrawlRun
from app.models.enums import CrawlRunStatus, CrawlRunType

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE_CHARS = 4000
MAX_LISTED_ERRORS = 20


def _utcnow() -> datetime:
    # DATETIME columns are naive and stored in UTC.
    return datetime.now(UTC).replace(tzinfo=None)


def _summarise_errors(result: CrawlResult) -> str | None:
    if not result.errors:
        return None
    lines = [f"{len(result.errors)} fetch error(s):"]
    lines += [f"- {e.reason}: {e.url}" for e in result.errors[:MAX_LISTED_ERRORS]]
    if len(result.errors) > MAX_LISTED_ERRORS:
        lines.append(f"... and {len(result.errors) - MAX_LISTED_ERRORS} more")
    return "\n".join(lines)[:MAX_ERROR_MESSAGE_CHARS]


def start_run(session: Session, target: CrawlTarget, run_type: CrawlRunType) -> CrawlRun:
    run = CrawlRun(
        source_id=target.source_id,
        run_type=run_type,
        status=CrawlRunStatus.RUNNING,
        started_at=_utcnow(),
    )
    session.add(run)
    session.commit()  # persist immediately so a crashed run remains visible
    return run


async def execute_crawl(
    session: Session,
    crawler: Crawler,
    target: CrawlTarget,
    fetcher: HttpFetcher,
    *,
    run_type: CrawlRunType = CrawlRunType.MANUAL,
) -> CrawlRun:
    """Run ``crawler`` against ``target`` and persist the outcome.

    Per-page failures yield ``partial`` (some pages fetched) or ``failed``
    (none fetched). An exception raised by the crawler marks the run
    ``failed`` and is re-raised after the record is saved.
    """
    run = start_run(session, target, run_type)
    log_ctx = {"crawler": crawler.name, "source_id": target.source_id, "crawl_run_id": run.id}
    logger.info("crawl started", extra={"event": "crawl.started", **log_ctx})

    try:
        result = await crawler.crawl(target, fetcher)
    except Exception as exc:
        run.status = CrawlRunStatus.FAILED
        run.error_message = f"{type(exc).__name__}: {exc}"[:MAX_ERROR_MESSAGE_CHARS]
        run.finished_at = _utcnow()
        session.commit()
        logger.exception("crawl crashed", extra={"event": "crawl.crashed", **log_ctx})
        raise

    run.pages_fetched = len(result.pages)
    run.candidates_found = result.candidates_found
    run.error_message = _summarise_errors(result)
    if not result.errors:
        run.status = CrawlRunStatus.SUCCEEDED
    elif result.pages:
        run.status = CrawlRunStatus.PARTIAL
    else:
        run.status = CrawlRunStatus.FAILED
    run.finished_at = _utcnow()
    session.commit()

    log = logger.info if run.status is CrawlRunStatus.SUCCEEDED else logger.warning
    log(
        "crawl finished",
        extra={
            "event": "crawl.finished",
            **log_ctx,
            "status": run.status.value,
            "pages_fetched": run.pages_fetched,
            "errors": len(result.errors),
        },
    )
    return run
