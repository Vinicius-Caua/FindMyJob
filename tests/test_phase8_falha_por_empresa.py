"""Phase 8 tests: one failing company never takes down its whole source."""

import httpx
from sqlmodel import select

from app.daos import company_board_dao, job_dao
from app.models import Job
from app.scrapers.greenhouse import GreenhouseSource
from app.scrapers.robots import RobotsGuard, set_robots_guard
from app.services.scraper_service import run_collection

BOARD = {
    "jobs": [
        {"id": 1, "title": "Dev Python", "absolute_url": "https://boards.greenhouse.io/x/jobs/1", "location": {"name": "São Paulo, Brazil"}},
        {"id": 2, "title": "Dev Go", "absolute_url": "https://boards.greenhouse.io/x/jobs/2", "location": {"name": "Berlin, Germany"}},
    ]
}


def _client(seen=None, dead=("dead",), empty=()):
    def handler(request):
        if seen is not None:
            seen.append(request.url.path)
        slug = request.url.path.split("/")[3]
        if slug in dead:
            return httpx.Response(404, json={})
        if slug in empty:
            return httpx.Response(200, json={"jobs": []})
        return httpx.Response(200, json=BOARD)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_dead_board_does_not_stop_the_others():
    src = GreenhouseSource(boards=["ok1", "dead", "ok2", "vaz"])
    jobs = src.fetch([], client=_client(empty=("vaz",)))
    assert {j.external_id for j in jobs} == {"ok1:1", "ok2:1"}
    assert src.board_results["dead"].status == "erro"
    ok1 = src.board_results["ok1"]
    assert (ok1.status, ok1.total, ok1.kept) == ("ok", 2, 1)
    assert src.board_results["vaz"].status == "vazio"


def test_robots_blocked_board():
    set_robots_guard(RobotsGuard(fetch=lambda c, u: (200, "User-agent: *\nDisallow: /v1/boards/blocked/")))
    src = GreenhouseSource(boards=["blocked", "ok1"])
    jobs = src.fetch([], client=_client())
    assert src.board_results["blocked"].status == "robots"
    assert "robots.txt" in src.board_results["blocked"].error
    assert [j.external_id for j in jobs] == ["ok1:1"]


def _job(ext, missed=0):
    return Job(source="greenhouse", external_id=ext, url=f"https://x.test/{ext}", title="Dev", company="E", content_hash=ext, missed_runs=missed)


def test_mark_missing_skips_failed_prefixes(db_session):
    db_session.add_all([_job("dead:1"), _job("ok1:9")])
    db_session.commit()
    job_dao.mark_missing_jobs(db_session, "greenhouse", set(), True, skip_prefixes={"dead:"})
    missed = {j.external_id: j.missed_runs for j in db_session.exec(select(Job)).all()}
    assert missed == {"dead:1": 0, "ok1:9": 1}


class _MockGreenhouse(GreenhouseSource):
    def __init__(self, client):
        super().__init__()
        self.mock_client = client

    def fetch(self, queries, client=None):
        return super().fetch(queries, client=self.mock_client)


def test_run_collection_uses_db_boards_and_records_results(db_session):
    stone = next(b for b in company_board_dao.list_boards(db_session, "greenhouse") if b.slug == "stone")
    company_board_dao.set_enabled(db_session, stone.id, False)
    db_session.add(_job("stone:1", missed=1))
    db_session.commit()
    seen = []
    report = run_collection(db_session, sources_override=[_MockGreenhouse(_client(seen=seen, dead=("c6bank",)))])
    assert "/v1/boards/stone/jobs" not in seen
    assert "/v1/boards/btgpactual/jobs" in seen
    rows = {b.slug: b for b in company_board_dao.list_boards(db_session, "greenhouse")}
    assert rows["btgpactual"].last_checked_at is not None and rows["btgpactual"].last_status == "ok"
    assert rows["c6bank"].last_status == "erro"
    assert rows["stone"].last_checked_at is None
    assert report.errors["greenhouse"].startswith("Empresas com falha: ")
    assert "c6bank" in report.errors["greenhouse"]
    closed = db_session.exec(select(Job).where(Job.external_id == "stone:1")).one()
    assert closed.status == "provavelmente_encerrada"
