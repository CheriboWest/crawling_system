"""Format-level parsing helpers for fetched pages.

These turn raw HTML / RSS into plain text and links. They do not decide
whether something is a competition — that is the extraction phase's job.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import feedparser
from bs4 import BeautifulSoup

from app.crawling.types import CrawledPage

_NON_CONTENT_TAGS = ("script", "style", "noscript", "template", "svg", "iframe")


@dataclass(frozen=True, slots=True)
class ParsedHtml:
    title: str | None
    text: str
    links: list[str]


@dataclass(frozen=True, slots=True)
class FeedEntry:
    title: str
    link: str | None
    summary: str
    published: str | None


def parse_html(page: CrawledPage) -> ParsedHtml:
    soup = BeautifulSoup(page.text, "html.parser")
    for tag in soup(_NON_CONTENT_TAGS):
        tag.decompose()

    title = soup.title.get_text(strip=True) if soup.title else None
    text = " ".join(soup.get_text(separator=" ").split())

    links: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(page.final_url, str(anchor["href"]).strip())
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https"):
            continue
        absolute = parts._replace(fragment="").geturl()
        if absolute not in seen:
            seen.add(absolute)
            links.append(absolute)
    return ParsedHtml(title=title or None, text=text, links=links)


def parse_feed(page: CrawledPage) -> list[FeedEntry]:
    """Parse an RSS/Atom document that was already fetched by ``HttpFetcher``.

    The text is parsed in-memory; feedparser never performs its own requests.
    """
    parsed = feedparser.parse(page.text)
    entries: list[FeedEntry] = []
    for item in parsed.entries:
        summary_html = item.get("summary", "") or ""
        summary = " ".join(BeautifulSoup(summary_html, "html.parser").get_text(" ").split())
        entries.append(
            FeedEntry(
                title=(item.get("title") or "").strip(),
                link=item.get("link"),
                summary=summary,
                published=item.get("published") or item.get("updated"),
            )
        )
    return entries
