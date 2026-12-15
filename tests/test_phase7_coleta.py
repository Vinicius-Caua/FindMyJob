"""Phase 7 tests: collection log, catch-up at startup and 'last collection' label."""

from datetime import timedelta
from typing import List, Optional

import httpx
import pytest
from sqlmodel import select

from app.daos.scrape_run_dao import get_last_finished_run
from app.models import Job, ScrapeRun, utc_now
from app.scrapers.base import JobSource, RawJob
from app.services import scraper_service
from app.services.scheduler_service import needs_catch_up
from app.services.scraper_service import describe_last_collection, run_collection_tracked


class _FakeSource(JobSource):
    name = "github"
    label = "GitHub"
    is_full_board = True

    def __init__(self, n: int):
        self.items = [
            RawJob(
                source="github",
                external_id=f"repo#{i}",
                url=f"https://github.com/x/y/issues/{i}",
                title=f"Dev Python {i}",
                company="Empresa",
                location="Remoto",
                description="Vaga Python.",
            )
            for i in range(n)
        ]

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        return self.items


class _ExplodingSource(_FakeSource):
    def fetch(self, queries, client=None):
        raise RuntimeError("boom")


def _count(session) -> int:
    return len(session.exec(select(ScrapeRun)).all())


def _add_run(session, minutes_ago: int) -> None:
    t = utc_now() - timedelta(minutes=minutes_ago)
    session.add(ScrapeRun(started_at=t, finished_at=t, trigger="scheduled"))
    session.commit()


@pytest.fixture()
def held_lock():
    scraper_service._collection_lock.acquire()
    try:
        yield
    finally:
        scraper_service._collection_lock.release()


def test_needs_catch_up():
    now = utc_now()
    assert needs_catch_up(None, now, 6) is True
    assert needs_catch_up(now - timedelta(hours=7), now, 6) is True
    assert needs_catch_up(now - timedelta(hours=2), now, 6) is False


def test_tracked_run_records_row(db_session):
    rep = run_collection_tracked(db_session, "manual", sources_override=[_FakeSource(2)])
    assert rep is not None
    run = get_last_finished_run(db_session)
    assert run.trigger == "manual" and run.new_jobs == 2 and run.finished_at is not None


def test_tracked_run_records_source_errors(db_session):
    run_collection_tracked(db_session, "manual", sources_override=[_ExplodingSource(0)])
    run = get_last_finished_run(db_session)
    assert "github" in run.errors_json and "boom" in run.errors_json


def test_tracked_run_finishes_row_when_collection_raises(db_session, monkeypatch):
    def _raise(*a, **k):
        raise RuntimeError("kaput")

    monkeypatch.setattr(scraper_service, "run_collection", _raise)
    with pytest.raises(RuntimeError):
        run_collection_tracked(db_session, "scheduled")
    run = get_last_finished_run(db_session)
    assert run.finished_at is not None and "_run" in run.errors_json and "kaput" in run.errors_json
    assert not scraper_service.is_collection_running()


def test_second_collection_refused_while_running(db_session, held_lock):
    assert run_collection_tracked(db_session, "manual", sources_override=[]) is None
    assert _count(db_session) == 0


def test_describe_last_collection_labels(db_session):
    assert describe_last_collection(db_session) == "Nenhuma coleta ainda"
    _add_run(db_session, 120)
    assert describe_last_collection(db_session) == "Última coleta: há 2 h"
    _add_run(db_session, 25)
    assert describe_last_collection(db_session) == "Última coleta: há 25 min"


def test_describe_last_collection_while_running(db_session, held_lock):
    assert describe_last_collection(db_session) == "Coletando agora…"


def test_refresh_shows_busy_message(client, held_lock):
    resp = client.post("/jobs/refresh", headers={"HX-Request": "true"})
    assert resp.status_code == 200
    assert "Já existe uma coleta em andamento" in resp.text


def test_header_widget_shows_last_collection(client, db_session):
    _add_run(db_session, 120)
    resp = client.get("/usage/header-widget")
    assert "Última coleta: há 2 h" in resp.text


class _SecondSource(_FakeSource):
    name = "remotive"
    label = "Remotive"

    def __init__(self, n: int):
        super().__init__(n)
        for rj in self.items:
            rj.source = "remotive"


def test_failed_upsert_does_not_poison_session(db_session, monkeypatch):
    from sqlalchemy.exc import OperationalError

    from app.daos import job_dao

    real = job_dao.upsert_job
    calls = {"n": 0}

    def flaky(session, job):
        calls["n"] += 1
        if calls["n"] == 2:
            # Fail inside a real flush, as a locked DB would, leaving the session needing rollback.
            session.add(job)
            real_flush = session.flush

            def _fail_flush(*a, **k):
                session.flush = real_flush
                try:
                    real_flush(*a, **k)
                finally:
                    pass
                raise OperationalError("INSERT", {}, Exception("database is locked"))

            session.flush = _fail_flush
            try:
                session.commit()
            finally:
                session.flush = real_flush
        return real(session, job)

    monkeypatch.setattr(job_dao, "upsert_job", flaky)
    rep = run_collection_tracked(
        db_session, "manual", sources_override=[_FakeSource(3), _SecondSource(2)]
    )
    assert rep is not None
    assert "github" in rep.errors and "locked" in rep.errors["github"]
    assert "remotive" not in rep.errors
    sources = {j.source for j in db_session.exec(select(Job)).all()}
    assert "remotive" in sources
    run = db_session.exec(select(ScrapeRun)).all()[-1]
    assert run.finished_at is not None


def test_finish_run_failure_does_not_mask_original_error(db_session, monkeypatch):
    def _raise(*a, **k):
        raise RuntimeError("original")

    def _bad_finish(*a, **k):
        raise RuntimeError("finish failed")

    monkeypatch.setattr(scraper_service, "run_collection", _raise)
    monkeypatch.setattr(scraper_service.scrape_run_dao, "finish_run", _bad_finish)
    with pytest.raises(RuntimeError, match="original"):
        run_collection_tracked(db_session, "scheduled")
    assert not scraper_service.is_collection_running()


def test_jobs_page_survives_visit_registration_failure(client, monkeypatch):
    from app.services import profile_service

    def _boom(*a, **k):
        raise RuntimeError("db locked")

    monkeypatch.setattr(profile_service, "register_jobs_visit", _boom)
    assert client.get("/jobs").status_code == 200


def test_scheduler_tolerates_sleeping_pc():
    from app.services.scheduler_service import _build_scheduler

    sched = _build_scheduler("America/Sao_Paulo")
    assert sched._job_defaults["misfire_grace_time"] == 3600
    assert sched._job_defaults["coalesce"] is True
