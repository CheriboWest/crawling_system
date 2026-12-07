"""Policy-enforcing async HTTP fetcher shared by all crawlers.

Responsibilities:
* identifies itself with the configured User-Agent;
* applies connect/read timeouts and a maximum response size;
* honours robots.txt (including Crawl-delay) unless explicitly disabled;
* enforces a minimum delay between requests to the same host and a global
  concurrency limit, so crawling is never aggressive;
* retries transient failures (timeouts, connection errors, 429, 5xx) with
  exponential backoff, honouring ``Retry-After`` up to a cap;
* raises ``FetchError`` with a safe, credential-free message otherwise.
"""

from __future__ import annotations

import asyncio
import email.utils
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from types import TracebackType
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.crawling.robots import RobotsPolicy
from app.crawling.types import CrawledPage, FetchError, RobotsDisallowedError

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
MAX_BACKOFF_SECONDS = 60.0
MAX_CRAWL_DELAY_SECONDS = 60.0
MAX_REDIRECTS = 5
DEFAULT_ACCEPT = (
    "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,"
    "application/xml;q=0.9,*/*;q=0.5"
)

Sleep = Callable[[float], Awaitable[None]]


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


class HttpFetcher:
    def __init__(
        self,
        *,
        user_agent: str,
        timeout_seconds: float,
        max_concurrency: int = 4,
        max_retries: int = 2,
        retry_backoff_seconds: float = 1.0,
        per_host_delay_seconds: float = 2.0,
        max_response_bytes: int = 5_000_000,
        respect_robots_txt: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._user_agent = user_agent
        self._max_retries = max_retries
        self._backoff = retry_backoff_seconds
        self._per_host_delay = per_host_delay_seconds
        self._max_bytes = max_response_bytes
        self._sleep = sleep
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._host_last_request: dict[str, float] = {}
        self._client = httpx.AsyncClient(
            headers={
                "User-Agent": user_agent,
                "Accept": DEFAULT_ACCEPT,
                "Accept-Language": "vi,en;q=0.8",
            },
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
            transport=transport,
        )
        self._robots = RobotsPolicy(self._client, user_agent) if respect_robots_txt else None

    @classmethod
    def from_settings(
        cls, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> HttpFetcher:
        return cls(
            user_agent=settings.crawl_user_agent,
            timeout_seconds=settings.crawl_request_timeout,
            max_concurrency=settings.crawl_max_concurrency,
            max_retries=settings.crawl_max_retries,
            retry_backoff_seconds=settings.crawl_retry_backoff_seconds,
            per_host_delay_seconds=settings.crawl_per_host_delay_seconds,
            max_response_bytes=settings.crawl_max_response_bytes,
            respect_robots_txt=settings.crawl_respect_robots_txt,
            transport=transport,
        )

    async def __aenter__(self) -> HttpFetcher:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    # -- public API -----------------------------------------------------------

    async def fetch(self, url: str) -> CrawledPage:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise FetchError(url, "unsupported or relative URL")
        host = parts.netloc.lower()

        host_delay = self._per_host_delay
        if self._robots is not None:
            if not await self._robots.is_allowed(url):
                logger.info(
                    "fetch skipped by robots.txt",
                    extra={"event": "crawl.robots_disallowed", "url": url},
                )
                raise RobotsDisallowedError(url)
            robots_delay = await self._robots.crawl_delay(url)
            if robots_delay is not None:
                host_delay = max(host_delay, min(robots_delay, MAX_CRAWL_DELAY_SECONDS))

        attempts = self._max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                async with self._semaphore:
                    await self._wait_for_host(host, host_delay)
                    return await self._fetch_once(url)
            except FetchError as error:
                error.attempts = attempt
                if not error.retryable or attempt == attempts:
                    logger.warning(
                        "fetch failed",
                        extra={
                            "event": "crawl.fetch_failed",
                            "url": url,
                            "reason": error.reason,
                            "status_code": error.status_code,
                            "attempts": attempt,
                            "retryable": error.retryable,
                        },
                    )
                    raise
                delay = self._retry_delay(attempt, error.retry_after)
                logger.info(
                    "transient fetch error; retrying",
                    extra={
                        "event": "crawl.fetch_retry",
                        "url": url,
                        "reason": error.reason,
                        "attempt": attempt,
                        "retry_in_seconds": round(delay, 2),
                    },
                )
                await self._sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    # -- internals ------------------------------------------------------------

    def _retry_delay(self, attempt: int, retry_after: float | None) -> float:
        backoff = self._backoff * (2 ** (attempt - 1))
        if retry_after is not None:
            backoff = max(backoff, retry_after)
        return min(backoff, MAX_BACKOFF_SECONDS)

    async def _wait_for_host(self, host: str, delay: float) -> None:
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._host_last_request.get(host)
            if last is not None:
                remaining = delay - (time.monotonic() - last)
                if remaining > 0:
                    await self._sleep(remaining)
            self._host_last_request[host] = time.monotonic()

    async def _fetch_once(self, url: str) -> CrawledPage:
        started = time.perf_counter()
        try:
            async with self._client.stream("GET", url) as response:
                status = response.status_code
                if status in RETRYABLE_STATUS_CODES:
                    raise FetchError(
                        url,
                        f"HTTP {status}",
                        status_code=status,
                        retryable=True,
                        retry_after=_parse_retry_after(response.headers.get("Retry-After")),
                    )
                if status >= 400:
                    raise FetchError(url, f"HTTP {status}", status_code=status, retryable=False)

                declared = response.headers.get("Content-Length")
                if declared and declared.isdigit() and int(declared) > self._max_bytes:
                    raise FetchError(url, "response too large", status_code=status)
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self._max_bytes:
                        raise FetchError(url, "response too large", status_code=status)

                text = bytes(body).decode(response.encoding or "utf-8", errors="replace")
                return CrawledPage(
                    url=url,
                    final_url=str(response.url),
                    status_code=status,
                    content_type=response.headers.get("Content-Type"),
                    text=text,
                    elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
                )
        except FetchError:
            raise
        except httpx.TimeoutException as exc:
            raise FetchError(url, f"timeout ({type(exc).__name__})", retryable=True) from exc
        except httpx.TooManyRedirects as exc:
            raise FetchError(url, "too many redirects") from exc
        except httpx.TransportError as exc:
            raise FetchError(
                url, f"transport error ({type(exc).__name__})", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise FetchError(url, f"HTTP client error ({type(exc).__name__})") from exc
