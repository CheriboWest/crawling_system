"""The crawler contract.

A crawler (collector) knows how to gather pages for one kind of source. It
receives a shared, policy-enforcing ``HttpFetcher`` instead of creating its own
HTTP client, so timeouts, retries, rate limits and robots.txt rules are applied
uniformly.

No concrete collectors exist yet: they are added per source in later phases.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.crawling.http_client import HttpFetcher
from app.crawling.types import CrawlResult, CrawlTarget


@runtime_checkable
class Crawler(Protocol):
    #: Stable identifier, used in logs and crawl-run records.
    name: str

    async def crawl(self, target: CrawlTarget, fetcher: HttpFetcher) -> CrawlResult:
        """Collect pages for ``target``.

        Implementations must:
        * fetch only through ``fetcher`` (never a private HTTP client);
        * record per-URL failures in ``CrawlResult.errors`` rather than raising,
          so one bad page does not abort the run;
        * raise only for failures that make the whole run meaningless.
        """
        ...
