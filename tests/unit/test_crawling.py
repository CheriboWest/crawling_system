import asyncio
from collections import Counter

import httpx
import pytest

from app.crawling.base import Crawler
from app.crawling.http_client import HttpFetcher, _parse_retry_after
from app.crawling.parsing import parse_feed, parse_html
from app.crawling.robots import origin_of
from app.crawling.types import (
    CrawledPage,
    CrawlResult,
    CrawlTarget,
    FetchError,
    RobotsDisallowedError,
    content_hash,
)
from app.models.enums import SourceType
from tests.conftest import make_settings

UA = "CDA-Test/1.0 (+https://example.org/bot)"


class Recorder:
    """httpx MockTransport handler driven by a per-path script of responses."""

    def __init__(self, routes: dict[str, list]) -> None:
        self.routes = {path: list(responses) for path, responses in routes.items()}
        self.calls: Counter[str] = Counter()
        self.user_agents: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls[path] += 1
        self.user_agents.append(request.headers.get("User-Agent", ""))
        script = self.routes.get(path)
        if not script:
            return httpx.Response(404)
        item = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(item, Exception):
            raise item
        return item


def make_fetcher(recorder: Recorder, sleeps: list[float] | None = None, **kwargs) -> HttpFetcher:
    async def fake_sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    params = dict(
        user_agent=UA,
        timeout_seconds=5,
        max_retries=2,
        retry_backoff_seconds=1.0,
        per_host_delay_seconds=0,
        respect_robots_txt=False,
    )
    params.update(kwargs)
    return HttpFetcher(transport=httpx.MockTransport(recorder), sleep=fake_sleep, **params)


def run(coro):
    return asyncio.run(coro)


async def _fetch(fetcher: HttpFetcher, url: str) -> CrawledPage:
    async with fetcher:
        return await fetcher.fetch(url)


def html(body: str, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(
        status, text=body, headers={"Content-Type": "text/html; charset=utf-8", **headers}
    )


# --- success path -------------------------------------------------------------


def test_fetch_success_returns_normalised_page():
    rec = Recorder({"/page": [html("<html><title>Cuộc thi</title></html>")]})
    page = run(_fetch(make_fetcher(rec), "https://site.test/page"))
    assert page.status_code == 200
    assert page.url == page.final_url == "https://site.test/page"
    assert "Cuộc thi" in page.text
    assert page.is_html
    assert len(page.content_hash) == 64
    assert page.elapsed_ms is not None
    assert rec.user_agents == [UA]


def test_fetcher_from_settings_uses_configured_user_agent():
    rec = Recorder({"/": [html("ok")]})
    settings = make_settings(crawl_user_agent="ConfiguredBot/2.0", crawl_respect_robots_txt=False)
    fetcher = HttpFetcher.from_settings(settings, transport=httpx.MockTransport(rec))
    run(_fetch(fetcher, "https://site.test/"))
    assert rec.user_agents == ["ConfiguredBot/2.0"]


# --- retries --------------------------------------------------------------------


def test_retries_transient_5xx_then_succeeds():
    sleeps: list[float] = []
    rec = Recorder({"/p": [httpx.Response(503), httpx.Response(502), html("ok")]})
    page = run(_fetch(make_fetcher(rec, sleeps), "https://site.test/p"))
    assert page.text == "ok"
    assert rec.calls["/p"] == 3
    assert sleeps == [1.0, 2.0]  # exponential backoff


def test_retries_exhausted_raises_retryable_error():
    rec = Recorder({"/p": [httpx.Response(500)]})
    with pytest.raises(FetchError) as excinfo:
        run(_fetch(make_fetcher(rec, max_retries=2), "https://site.test/p"))
    err = excinfo.value
    assert err.retryable and err.status_code == 500 and err.attempts == 3
    assert rec.calls["/p"] == 3


def test_timeout_is_retried_then_reported():
    rec = Recorder({"/slow": [httpx.ReadTimeout("timed out")]})
    with pytest.raises(FetchError, match="timeout") as excinfo:
        run(_fetch(make_fetcher(rec, max_retries=1), "https://site.test/slow"))
    assert excinfo.value.retryable
    assert rec.calls["/slow"] == 2


def test_connection_error_is_retried():
    rec = Recorder({"/p": [httpx.ConnectError("refused"), html("ok")]})
    assert run(_fetch(make_fetcher(rec), "https://site.test/p")).text == "ok"


def test_client_errors_are_not_retried():
    rec = Recorder({"/missing": [httpx.Response(404)]})
    with pytest.raises(FetchError) as excinfo:
        run(_fetch(make_fetcher(rec), "https://site.test/missing"))
    assert excinfo.value.status_code == 404
    assert not excinfo.value.retryable
    assert rec.calls["/missing"] == 1


def test_429_honours_retry_after():
    sleeps: list[float] = []
    rec = Recorder({"/p": [httpx.Response(429, headers={"Retry-After": "7"}), html("ok")]})
    run(_fetch(make_fetcher(rec, sleeps), "https://site.test/p"))
    assert sleeps == [7.0]


def test_retry_after_parsing():
    assert _parse_retry_after("12") == 12.0
    assert _parse_retry_after(None) is None
    assert _parse_retry_after("garbage") is None
    assert _parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0  # in the past


# --- safety limits ----------------------------------------------------------------


def test_response_size_limit_enforced():
    rec = Recorder({"/big": [html("x" * 5000)]})
    with pytest.raises(FetchError, match="too large"):
        run(_fetch(make_fetcher(rec, max_response_bytes=1024), "https://site.test/big"))


@pytest.mark.parametrize("url", ["ftp://site.test/x", "/relative", "javascript:alert(1)"])
def test_rejects_non_http_urls(url):
    rec = Recorder({})
    with pytest.raises(FetchError, match="unsupported"):
        run(_fetch(make_fetcher(rec), url))
    assert not rec.calls


def test_per_host_delay_applied_between_requests():
    sleeps: list[float] = []
    rec = Recorder({"/a": [html("a")], "/b": [html("b")]})
    fetcher = make_fetcher(rec, sleeps, per_host_delay_seconds=3)

    async def go() -> None:
        async with fetcher:
            await fetcher.fetch("https://site.test/a")
            await fetcher.fetch("https://site.test/b")

    run(go())
    assert len(sleeps) == 1 and 2.5 < sleeps[0] <= 3


# --- robots.txt -------------------------------------------------------------------

ROBOTS = "User-agent: *\nDisallow: /private\nCrawl-delay: 5\n"


def test_robots_disallow_blocks_fetch():
    rec = Recorder({"/robots.txt": [httpx.Response(200, text=ROBOTS)], "/private/x": [html("no")]})
    with pytest.raises(RobotsDisallowedError):
        run(_fetch(make_fetcher(rec, respect_robots_txt=True), "https://site.test/private/x"))
    assert rec.calls["/private/x"] == 0


def test_robots_allow_and_crawl_delay_respected():
    sleeps: list[float] = []
    rec = Recorder(
        {
            "/robots.txt": [httpx.Response(200, text=ROBOTS)],
            "/a": [html("a")],
            "/b": [html("b")],
        }
    )
    fetcher = make_fetcher(rec, sleeps, respect_robots_txt=True, per_host_delay_seconds=1)

    async def go() -> None:
        async with fetcher:
            await fetcher.fetch("https://site.test/a")
            await fetcher.fetch("https://site.test/b")

    run(go())
    assert rec.calls["/robots.txt"] == 1  # cached per origin
    assert len(sleeps) == 1 and sleeps[0] > 4  # Crawl-delay: 5 beats the 1s default


def test_missing_robots_allows_crawling():
    rec = Recorder({"/robots.txt": [httpx.Response(404)], "/a": [html("a")]})
    assert (
        run(_fetch(make_fetcher(rec, respect_robots_txt=True), "https://site.test/a")).text == "a"
    )


@pytest.mark.parametrize("status", [401, 403, 500, 503])
def test_restricted_or_unavailable_robots_blocks_crawling(status):
    rec = Recorder({"/robots.txt": [httpx.Response(status)], "/a": [html("a")]})
    with pytest.raises(RobotsDisallowedError):
        run(_fetch(make_fetcher(rec, respect_robots_txt=True), "https://site.test/a"))
    assert rec.calls["/a"] == 0


def test_origin_of():
    assert origin_of("https://Site.Test:8443/a?b=1") == "https://site.test:8443"
    with pytest.raises(ValueError):
        origin_of("/relative")


# --- crawler protocol & types -----------------------------------------------------


class StaticCrawler:
    name = "static"

    def __init__(self, paths: list[str]) -> None:
        self.paths = paths

    async def crawl(self, target: CrawlTarget, fetcher: HttpFetcher) -> CrawlResult:
        result = CrawlResult(target=target)
        for path in self.paths:
            try:
                result.pages.append(await fetcher.fetch(target.base_url + path))
            except FetchError as exc:
                result.errors.append(exc)
        return result


def test_crawler_protocol_conformance_and_error_collection():
    crawler = StaticCrawler(["/ok", "/gone"])
    assert isinstance(crawler, Crawler)
    target = CrawlTarget(
        source_id=1, name="Test", base_url="https://site.test", source_type=SourceType.OTHER
    )
    rec = Recorder({"/ok": [html("ok")], "/gone": [httpx.Response(410)]})

    async def go() -> CrawlResult:
        async with make_fetcher(rec) as fetcher:
            return await crawler.crawl(target, fetcher)

    result = run(go())
    assert [p.text for p in result.pages] == ["ok"]
    assert [e.status_code for e in result.errors] == [410]


def test_content_hash_normalises_whitespace():
    assert content_hash("a  b\n c") == content_hash("a b c")
    assert content_hash("a b") != content_hash("a c")


# --- parsing helpers ----------------------------------------------------------------


def _page(text: str, url: str = "https://site.test/news/") -> CrawledPage:
    return CrawledPage(url=url, final_url=url, status_code=200, content_type="text/html", text=text)


def test_parse_html_extracts_title_text_and_absolute_links():
    doc = """<html><head><title> Cuộc thi Khởi nghiệp </title><script>var x=1;</script></head>
    <body><h1>Hackathon 2027</h1><a href="/c/1">One</a><a href="2#frag">Two</a>
    <a href="mailto:a@b.c">Mail</a><a href="/c/1">Dup</a></body></html>"""
    parsed = parse_html(_page(doc))
    assert parsed.title == "Cuộc thi Khởi nghiệp"
    assert "Hackathon 2027" in parsed.text and "var x" not in parsed.text
    assert parsed.links == ["https://site.test/c/1", "https://site.test/news/2"]


def test_parse_feed_from_fetched_text():
    rss = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>T</title>
    <item><title>AI Challenge</title><link>https://site.test/ai</link>
    <description>&lt;p&gt;Deadline &lt;b&gt;soon&lt;/b&gt;&lt;/p&gt;</description>
    <pubDate>Mon, 07 Dec 2026 00:00:00 GMT</pubDate></item></channel></rss>"""
    entries = parse_feed(_page(rss, "https://site.test/feed"))
    assert len(entries) == 1
    assert entries[0].title == "AI Challenge"
    assert entries[0].link == "https://site.test/ai"
    assert entries[0].summary == "Deadline soon"
    assert entries[0].published
