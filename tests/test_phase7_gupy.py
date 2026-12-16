"""Fase 7: Gupy com mais termos, mais páginas e pausa de 1 s."""

import json
from types import SimpleNamespace

import httpx
import pytest

from app.config import get_settings
from app.models import Profile
from app.scrapers import gupy as gupy_module
from app.scrapers.gupy import GupySource
from app.services.scraper_service import derive_queries


def _html(start: int, count: int = 12, total: int = 999) -> str:
    items = [
        {"id": start + i, "name": f"Vaga {start + i}", "jobUrl": f"https://x.gupy.io/{start + i}"}
        for i in range(count)
    ]
    data = {"props": {"pageProps": {"initialJobList": {"data": items, "pagination": {"total": total}}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'


def _profile(lo: str, hi: str, tags=None) -> Profile:
    return Profile(
        seniority=lo,
        seniority_min=lo,
        seniority_max=hi,
        tags_interest_json=json.dumps(tags or []),
    )


def test_derive_queries_fits_gupy_limit_and_keeps_one_base_per_level():
    tags = [f"tag{i}" for i in range(10)]
    p = _profile("junior", "pleno", tags)
    result = derive_queries(p)
    assert result == tags[:6] + ["desenvolvedor júnior", "desenvolvedor pleno"]
    assert len(result) <= get_settings().gupy_max_queries
    few = ["a", "b", "c"]
    assert derive_queries(_profile("junior", "pleno", few)) == few + ["desenvolvedor júnior", "desenvolvedor pleno"]


def test_derive_queries_ranges_edge_cases():
    assert derive_queries(_profile("transicao_de_carreira", "junior")) == ["desenvolvedor júnior"]
    assert derive_queries(_profile("estagio", "junior")) == ["estágio tecnologia", "desenvolvedor júnior"]
    assert derive_queries(_profile("junior", "senior", ["desenvolvedor júnior"])) == [
        "desenvolvedor júnior",
        "desenvolvedor pleno",
        "desenvolvedor sênior",
    ]


def test_gupy_fetch_respects_limits_and_delay(monkeypatch):
    calls = []

    def fake_get(client, url, params=None, headers=None, delay=None, max_retries=2):
        calls.append((url, delay))
        return SimpleNamespace(text=_html(len(calls) * 100))

    monkeypatch.setattr(gupy_module, "http_get_with_retry", fake_get)
    GupySource().fetch([f"t{i}" for i in range(10)], client=SimpleNamespace())
    assert len(calls) == 8 * 5
    assert all(d == 1.0 for _, d in calls)


def test_gupy_blocked_page_stops_term_and_continues(monkeypatch):
    urls = []

    def fake_get(client, url, params=None, headers=None, delay=None, max_retries=2):
        urls.append(url)
        if url.endswith("term=a&page=2"):
            return SimpleNamespace(text="<html>blocked</html>")
        return SimpleNamespace(text=_html(len(urls) * 100))

    monkeypatch.setattr(gupy_module, "http_get_with_retry", fake_get)
    GupySource(max_pages=3, max_queries=2).fetch(["a", "b"], client=SimpleNamespace())
    base = "https://portal.gupy.io/job-search/term="
    assert urls == [
        f"{base}a",
        f"{base}a&page=2",
        f"{base}b",
        f"{base}b&page=2",
        f"{base}b&page=3",
    ]


def test_gupy_http_error_stops_everything_and_keeps_jobs(monkeypatch):
    urls = []

    def fake_get(client, url, params=None, headers=None, delay=None, max_retries=2):
        urls.append(url)
        if len(urls) == 1:
            return SimpleNamespace(text=_html(1, 12, total=12))
        raise httpx.HTTPStatusError("403", request=httpx.Request("GET", url), response=httpx.Response(403))

    monkeypatch.setattr(gupy_module, "http_get_with_retry", fake_get)
    source = GupySource()
    jobs = source.fetch(["a", "b", "c"], client=SimpleNamespace())
    assert len(jobs) == 12
    assert len(urls) == 2
    assert "Gupy interrompida em 'b'" in source.last_error


def test_gupy_first_request_error_returns_empty_with_last_error(monkeypatch):
    urls = []

    def fake_get(client, url, params=None, headers=None, delay=None, max_retries=2):
        urls.append(url)
        raise httpx.HTTPStatusError("429", request=httpx.Request("GET", url), response=httpx.Response(429))

    monkeypatch.setattr(gupy_module, "http_get_with_retry", fake_get)
    source = GupySource()
    assert source.fetch(["a", "b"], client=SimpleNamespace()) == []
    assert len(urls) == 1
    assert source.last_error


def test_run_collection_records_partial_error_and_saves_jobs(db_session):
    from app.daos import job_dao
    from app.scrapers.base import RawJob
    from app.services import scraper_service

    class _PartialSource:
        name = "partial"
        label = "Partial"
        is_full_board = False
        last_error = "x"

        def fetch(self, queries, client=None):
            return [RawJob(source="partial", external_id="1", url="https://e.com/1", title="Dev Python", company="C")]

    report = scraper_service.run_collection(db_session, sources_override=[_PartialSource()])
    assert report.errors["partial"] == "x"
    assert report.new_jobs == 1
    assert job_dao.search_jobs(db_session, include_closed=True)[1] == 1


def test_retry_backoff_is_at_least_one_second(monkeypatch):
    import httpx

    from app.config import get_settings
    from app.scrapers import base

    settings = get_settings()
    monkeypatch.setattr(settings, "testing", False, raising=False)
    sleeps: list[float] = []
    monkeypatch.setattr(base.time, "sleep", lambda s: sleeps.append(s))
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(429 if calls["n"] == 1 else 200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    base.http_get_with_retry(client, "https://x.test/", delay=1.0)
    assert calls["n"] == 2
    # per-host pacing: the first request waits after the robots.txt fetch; the retry waits ~max(1.0, 0.6)
    assert len(sleeps) == 2 and all(s >= 0.99 for s in sleeps)


def test_retry_backoff_works_without_delay(monkeypatch):
    import httpx

    from app.config import get_settings
    from app.scrapers import base

    monkeypatch.setattr(get_settings(), "testing", False, raising=False)
    sleeps: list[float] = []
    monkeypatch.setattr(base.time, "sleep", lambda s: sleeps.append(s))
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    base.http_get_with_retry(client, "https://x.test/", delay=0)
    assert sleeps == []
