"""Phase 8 tests: per-source details on each run; 'teste' runs never count as last collection."""

import json
from datetime import timedelta
from typing import List, Optional

import httpx

from app.daos import scrape_run_dao
from app.models import ScrapeRun, utc_now
from app.scrapers.base import JobSource, RawJob
from app.scrapers.robots import RobotsDisallowed
from app.services import scraper_service
from app.services.scraper_service import describe_last_collection, run_collection, run_collection_tracked


class _Fake(JobSource):
    name = "github"
    label = "GitHub"

    def __init__(self, n=3, name="github"):
        self.name = name
        self.items = [
            RawJob(source=name, external_id=f"{name}#{i}", url=f"https://x.test/{name}/{i}", title=f"Dev {i}", company="E", description="Python")
            for i in range(n)
        ]

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        return self.items


class _Boom(_Fake):
    def fetch(self, queries, client=None):
        raise RuntimeError("boom")


class _Blocked(_Fake):
    def fetch(self, queries, client=None):
        raise RobotsDisallowed("https://x/y")


def test_source_details_content(db_session):
    report = run_collection(db_session, sources_override=[_Fake(3), _Boom(name="ciee"), _Blocked(name="programathor")])
    assert report.source_details["github"] == {"fetched": 3, "new": 3, "updated": 0, "closed": 0, "error": "", "robots_blocked": 0}
    assert report.source_details["ciee"]["error"] == "boom"
    assert report.source_details["programathor"]["robots_blocked"] == 1
    assert "robots.txt" in report.source_details["programathor"]["error"]


def test_test_run_is_not_last_collection(db_session):
    run_collection_tracked(db_session, "teste", sources_override=[_Fake(2)])
    assert scrape_run_dao.get_last_finished_run(db_session) is None
    assert describe_last_collection(db_session) == "Nenhuma coleta ainda"
    run = scrape_run_dao.get_last_finished_run(db_session, include_tests=True)
    assert run is not None and run.trigger == "teste"
    assert json.loads(run.source_details_json)["github"]["fetched"] == 2


def test_latest_source_details_merges_runs(db_session):
    old = utc_now() - timedelta(hours=2)
    db_session.add(ScrapeRun(started_at=old, finished_at=old, trigger="scheduled",
                             source_details_json=json.dumps({"github": {"fetched": 1}, "ciee": {"fetched": 2}})))
    new = utc_now() - timedelta(minutes=5)
    db_session.add(ScrapeRun(started_at=new, finished_at=new, trigger="teste",
                             source_details_json=json.dumps({"github": {"fetched": 5}})))
    db_session.commit()
    details = scrape_run_dao.get_latest_source_details(db_session)
    assert details["github"]["fetched"] == 5 and details["github"]["finished_at"] == new
    assert details["ciee"]["fetched"] == 2 and details["ciee"]["finished_at"] == old


def test_source_names_passed_to_registry(db_session, monkeypatch):
    seen = {}

    def fake_enabled(names=None):
        seen["names"] = names
        return [_Fake(1)]

    monkeypatch.setattr(scraper_service, "get_enabled_sources", fake_enabled)
    run_collection_tracked(db_session, "teste", source_names=["github"])
    assert seen["names"] == ["github"]
