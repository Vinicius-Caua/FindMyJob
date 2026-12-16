"""Phase 8 tests: robots.txt guard on every collection request."""

from datetime import datetime
from pathlib import Path

import httpx
import pytest

from app.scrapers import base
from app.scrapers.robots import RobotsDisallowed, RobotsGuard, parse_robots, set_robots_guard

CASES = [
    ("User-agent: *\nDisallow: /api/\nAllow: /api/public\n", "/api/public/x", True),
    ("User-agent: *\nDisallow: /api/\nAllow: /api/public\n", "/api/x", False),
    ("User-agent: *\nDisallow: /api/\n", "/", True),
    ("User-agent: findmyjob\nDisallow: /a\n\nUser-agent: *\nDisallow: /\n", "/b", True),
    ("User-agent: findmyjob\nDisallow: /a\n\nUser-agent: *\nDisallow: /\n", "/a", False),
    ("User-agent: FindMyJob\nDisallow: /x\n", "/x", False),
    ("User-agent: LinkedInBot\nAllow: /v1/companies/\n\nUser-agent: *\nDisallow: /\n", "/v1/companies/BoschGroup/postings", False),
    ("User-agent: *\nDisallow: /*.json$\n", "/x.json", False),
    ("User-agent: *\nDisallow: /*.json$\n", "/x.json?a=1", True),
    ("User-agent: *\nDisallow: /*.json$\n", "/x.jsonp", True),
    ("User-agent: *\nAllow: /p\nDisallow: /p\n", "/p", True),
    ("User-agent: *\nDisallow:\n", "/anything", True),
    ("User-agent: *\nDisallow: /search?q=\n", "/search?q=x", False),
    ("User-agent: *\nDisallow: /search?q=\n", "/search", True),
    ("User-agent: a\nUser-agent: *\nDisallow: /z\n", "/z", False),
    ("# c\nUser-agent: * # x\nDisallow: /q # y\n", "/q", False),
    ("\x00\xff<html>garbage</html>\nDisallow /x", "/x", True),
    ("User-agent: other\nDisallow: /\n", "/x", True),
]


@pytest.mark.parametrize("text,path,expected", CASES)
def test_parse_robots_cases(text, path, expected):
    assert parse_robots(text).allows(path) is expected


def test_crawl_delay_parsed():
    assert parse_robots("User-agent: *\nCrawl-delay: 2\n").crawl_delay == 2.0


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _fetcher(status, text, calls):
    def fetch(client, url):
        calls.append(url)
        return status, text
    return fetch


def test_4xx_allows_and_caches():
    calls = []
    guard = RobotsGuard(fetch=_fetcher(404, "", calls))
    guard.check(None, "https://h.example/a")
    guard.check(None, "https://h.example/b")
    assert calls == ["https://h.example/robots.txt"]


def test_5xx_blocks_for_ten_minutes():
    calls = []
    clock = _Clock()
    guard = RobotsGuard(fetch=_fetcher(503, "", calls), clock=clock)
    with pytest.raises(RobotsDisallowed):
        guard.check(None, "https://h.example/a")
    clock.t += 599
    with pytest.raises(RobotsDisallowed):
        guard.check(None, "https://h.example/a")
    assert len(calls) == 1
    clock.t += 2
    with pytest.raises(RobotsDisallowed):
        guard.check(None, "https://h.example/a")
    assert len(calls) == 2


def test_disallow_message_and_24h_ttl():
    calls = []
    clock = _Clock()
    guard = RobotsGuard(fetch=_fetcher(200, "User-agent: *\nDisallow: /x", calls), clock=clock)
    with pytest.raises(RobotsDisallowed) as exc:
        guard.check(None, "https://h.example/x")
    assert str(exc.value) == "bloqueado pelo robots.txt: https://h.example/x"
    guard.check(None, "https://h.example/ok")
    assert len(calls) == 1
    clock.t += 86401
    guard.check(None, "https://h.example/ok")
    assert len(calls) == 2


def test_robots_url_itself_not_checked():
    calls = []
    guard = RobotsGuard(fetch=_fetcher(200, "User-agent: *\nDisallow: /", calls))
    guard.check(None, "https://h.example/robots.txt")
    assert calls == []


def test_wait_turn_uses_crawl_delay_per_host():
    sleeps = []
    clock = _Clock()
    guard = RobotsGuard(fetch=_fetcher(200, "User-agent: *\nCrawl-delay: 3\n", []), clock=clock, sleep=sleeps.append)
    guard.check(None, "https://h.example/a")
    guard.wait_turn("https://h.example/a", 1.0)
    guard.wait_turn("https://h.example/b", 1.0)
    # the robots.txt fetch counts as a request to the host, so the first page also waits
    assert sleeps == [pytest.approx(3.0), pytest.approx(3.0)]
    guard.wait_turn("https://other.example/a", 1.0)
    assert sleeps == [pytest.approx(3.0), pytest.approx(3.0)]


def _calls_handler(seen, response):
    def handler(request):
        seen.append(str(request.url))
        return response(request)
    return handler


def test_http_get_checks_params_before_request():
    seen = []
    set_robots_guard(RobotsGuard(fetch=lambda c, u: (200, "User-agent: *\nDisallow: /s?q=")))
    client = httpx.Client(transport=httpx.MockTransport(_calls_handler(seen, lambda r: httpx.Response(200, json={}))))
    with pytest.raises(RobotsDisallowed):
        base.http_get_with_retry(client, "https://h.example/s", params={"q": "a"})
    assert seen == []


def test_http_get_checks_redirect_target_host():
    seen = []

    def fetch(client, url):
        if "other.example" in url:
            return 200, "User-agent: *\nDisallow: /"
        return 404, ""

    set_robots_guard(RobotsGuard(fetch=fetch))
    client = httpx.Client(
        transport=httpx.MockTransport(
            _calls_handler(seen, lambda r: httpx.Response(302, headers={"Location": "https://other.example/y"}))
        )
    )
    with pytest.raises(RobotsDisallowed):
        base.http_get_with_retry(client, "https://h.example/x")
    assert seen == ["https://h.example/x"]


def test_disallowed_is_not_retried():
    seen = []
    calls = []
    set_robots_guard(RobotsGuard(fetch=_fetcher(200, "User-agent: *\nDisallow: /", calls)))
    client = httpx.Client(transport=httpx.MockTransport(_calls_handler(seen, lambda r: httpx.Response(200))))
    with pytest.raises(RobotsDisallowed):
        base.http_get_with_retry(client, "https://h.example/x", max_retries=2)
    assert len(calls) == 1 and seen == []


def test_gupy_stops_on_robots_block():
    from app.scrapers.gupy import GupySource

    set_robots_guard(RobotsGuard(fetch=lambda c, u: (200, "User-agent: *\nDisallow: /")))
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="")))
    src = GupySource()
    assert src.fetch(["python"], client=client) == []
    assert src.last_error.startswith("Gupy interrompida em")
    assert "robots.txt" in src.last_error


def test_parse_iso_datetime_accepts_utc_suffix():
    assert base.parse_iso_datetime("2026-12-10 13:24:56 UTC") == datetime(2026, 12, 10, 13, 24, 56)


def test_no_source_bypasses_the_guard():
    scrapers = Path(base.__file__).parent
    for path in scrapers.glob("*.py"):
        if path.name in {"base.py", "robots.py"}:
            continue
        text = path.read_text(encoding="utf-8")
        for needle in ("client.get(", "http.get(", "httpx.get("):
            assert needle not in text, f"{path.name} usa {needle}"
