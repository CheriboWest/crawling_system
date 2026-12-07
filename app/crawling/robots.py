"""robots.txt policy with per-origin caching.

Rules (conservative interpretation of RFC 9309):
* 2xx                 -> parse and obey the rules;
* 404 / 410 / other 4xx -> no restrictions published, allow;
* 401 / 403           -> treat as "access restricted", disallow everything;
* 429 / 5xx / network -> robots.txt unreachable, disallow everything (retry
  after the cache TTL).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

logger = logging.getLogger(__name__)

MAX_ROBOTS_BYTES = 512 * 1024


@dataclass(slots=True)
class _CachedRules:
    parser: RobotFileParser | None  # None means "no rules"
    allow_all: bool
    fetched_at: float


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"not an absolute http(s) URL: {url!r}")
    return f"{parts.scheme}://{parts.netloc.lower()}"


class RobotsPolicy:
    def __init__(
        self, client: httpx.AsyncClient, user_agent: str, *, cache_ttl_seconds: float = 3600
    ) -> None:
        self._client = client
        self._user_agent = user_agent
        self._ttl = cache_ttl_seconds
        self._cache: dict[str, _CachedRules] = {}

    async def _load(self, origin: str) -> _CachedRules:
        cached = self._cache.get(origin)
        if cached and time.monotonic() - cached.fetched_at < self._ttl:
            return cached

        robots_url = f"{origin}/robots.txt"
        allow_all = False
        parser: RobotFileParser | None = None
        try:
            response = await self._client.get(robots_url)
        except httpx.HTTPError as exc:
            logger.warning(
                "robots.txt unreachable; disallowing origin",
                extra={
                    "event": "robots.unreachable",
                    "origin": origin,
                    "error_type": type(exc).__name__,
                },
            )
        else:
            status = response.status_code
            if 200 <= status < 300:
                parser = RobotFileParser()
                parser.parse(response.text[:MAX_ROBOTS_BYTES].splitlines())
            elif status in (401, 403):
                logger.info(
                    "robots.txt access restricted; disallowing origin",
                    extra={"event": "robots.restricted", "origin": origin, "status_code": status},
                )
            elif 400 <= status < 500 and status != 429:
                allow_all = True
            else:
                logger.warning(
                    "robots.txt temporarily unavailable; disallowing origin",
                    extra={"event": "robots.unavailable", "origin": origin, "status_code": status},
                )

        rules = _CachedRules(parser=parser, allow_all=allow_all, fetched_at=time.monotonic())
        self._cache[origin] = rules
        return rules

    async def is_allowed(self, url: str) -> bool:
        rules = await self._load(origin_of(url))
        if rules.allow_all:
            return True
        if rules.parser is None:
            return False
        return rules.parser.can_fetch(self._user_agent, url)

    async def crawl_delay(self, url: str) -> float | None:
        rules = await self._load(origin_of(url))
        if rules.parser is None:
            return None
        delay = rules.parser.crawl_delay(self._user_agent)
        return float(delay) if delay is not None else None
