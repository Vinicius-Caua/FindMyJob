"""Phase 8 review fixes: robots.txt edge cases, per-board isolation, redirects and Fontes inputs."""

import httpx
import pytest
from sqlmodel import Session, select

from app.daos import company_board_dao
from app.db import get_engine
from app.models import CompanyBoard
from app.scrapers import base
from app.scrapers.greenhouse import GreenhouseSource
from app.scrapers.robots import (
    MAX_ROBOTS_BYTES,
    RobotsDisallowed,
    RobotsGuard,
    _default_fetch,
    parse_robots,
    set_robots_guard,
)
from app.services import company_probe_service, sources_service


def test_bom_at_start_of_robots_is_ignored():
    assert parse_robots("﻿User-agent: *\nDisallow: /x\n").allows("/x") is False


@pytest.mark.parametrize("value", ["inf", "nan", "-1", "abc"])
def test_invalid_crawl_delay_is_ignored(value):
    rules = parse_robots(f"User-agent: *\nCrawl-delay: {value}\n")
    assert rules.crawl_delay is None and rules.allows("/") is True


def test_huge_crawl_delay_skips_the_host():
    rules = parse_robots("User-agent: *\nCrawl-delay: 3600\n")
    assert rules.allows("/") is False and rules.crawl_delay == 60.0


def test_robots_429_blocks_for_now():
    guard = RobotsGuard(fetch=lambda c, u: (429, ""), sleep=lambda s: None)
    with pytest.raises(RobotsDisallowed):
        guard.check(None, "https://h.example/a")


def test_robots_body_is_capped_in_bytes():
    body = ("é" * 400000).encode("utf-8")  # 800000 bytes
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)))
    status, text = _default_fetch(client, "https://h.example/robots.txt")
    assert status == 200 and len(text.encode("utf-8")) <= MAX_ROBOTS_BYTES + 3


def test_redirect_loop_is_not_retried():
    seen = []

    def handler(request):
        seen.append(1)
        return httpx.Response(302, headers={"location": str(request.url)})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.TooManyRedirects):
        base.http_get_with_retry(client, "https://h.example/loop", delay=0)
    assert len(seen) == base.MAX_REDIRECTS + 1


def _gh_client():
    good = {"jobs": [{"id": 1, "title": "Dev", "absolute_url": "https://x/1", "location": {"name": "Remote"}}]}

    def handler(request):
        return httpx.Response(200, json=[] if "/boards/broken/" in request.url.path else good)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_unexpected_payload_fails_only_that_board():
    src = GreenhouseSource(boards=["broken", "fine"])
    jobs = src.fetch([], client=_gh_client())
    assert src.board_results["broken"].status == "erro"
    assert src.board_results["fine"].status == "ok" and len(jobs) == 1


def test_probe_survives_unexpected_payload(db_session):
    results = company_probe_service.probe_company(db_session, "broken", client=_gh_client(), sleep=lambda s: None)
    assert results[0].ats == "greenhouse" and results[0].status == "erro"


def test_add_board_turns_a_disabled_board_back_on(client):
    with Session(get_engine()) as s:
        board = company_board_dao.add_board(s, "lever", "acme", origin="padrao")
        company_board_dao.set_enabled(s, board.id, False)
    assert client.post("/sources/boards", data={"ats": "lever", "slug": "acme"}).status_code == 200
    with Session(get_engine()) as s:
        row = s.exec(select(CompanyBoard).where(CompanyBoard.slug == "acme")).one()
        assert row.enabled is True and row.origin == "padrao"


def test_company_name_is_capped(client, monkeypatch):
    seen = []
    monkeypatch.setattr(company_probe_service, "probe_company", lambda s, name, client=None, sleep=None: seen.append(name) or [])
    client.post("/sources/company-test", data={"company": "a" * 5000})
    assert seen and len(seen[0]) == 80


def test_all_boards_blocked_shows_robots_label():
    src = GreenhouseSource(boards=[])
    details = {"fetched": 0, "error": "Empresas com falha: acme (robots)"}
    assert sources_service._status_label(src, details) == "bloqueada pelo robots.txt"
