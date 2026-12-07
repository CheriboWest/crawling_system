"""Normalised data structures shared by every crawler."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.models.enums import SourceType


def content_hash(text: str) -> str:
    """SHA-256 over whitespace-normalised text, for change detection and dedup."""
    normalised = " ".join(text.split())
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CrawlTarget:
    """What a crawler needs to know about a source, decoupled from the ORM."""

    source_id: int | None
    name: str
    base_url: str
    source_type: SourceType


@dataclass(frozen=True, slots=True)
class CrawledPage:
    """A successfully fetched document, normalised across fetch methods."""

    url: str  # URL that was requested
    final_url: str  # URL after redirects
    status_code: int
    content_type: str | None
    text: str
    fetched_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    elapsed_ms: float | None = None

    @property
    def content_hash(self) -> str:
        return content_hash(self.text)

    @property
    def is_html(self) -> bool:
        return bool(self.content_type and "html" in self.content_type.lower())


class FetchError(Exception):
    """A fetch that did not produce a usable page.

    ``retryable`` marks transient failures (timeouts, connection errors,
    HTTP 429/5xx). Messages never contain request headers or credentials.
    """

    def __init__(
        self,
        url: str,
        reason: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        attempts: int = 1,
        retry_after: float | None = None,
    ) -> None:
        self.url = url
        self.reason = reason
        self.status_code = status_code
        self.retryable = retryable
        self.attempts = attempts
        # Seconds the server asked us to wait (from Retry-After), if any.
        self.retry_after = retry_after
        super().__init__(f"{reason} ({url})")


class RobotsDisallowedError(FetchError):
    """The site's robots.txt does not permit fetching this URL."""

    def __init__(self, url: str) -> None:
        super().__init__(url, "disallowed by robots.txt", retryable=False, attempts=0)


@dataclass(slots=True)
class CrawlResult:
    """Outcome of running a crawler against one target."""

    target: CrawlTarget
    pages: list[CrawledPage] = field(default_factory=list)
    errors: list[FetchError] = field(default_factory=list)
    # Number of candidate competition pages identified (0 until extraction exists).
    candidates_found: int = 0
