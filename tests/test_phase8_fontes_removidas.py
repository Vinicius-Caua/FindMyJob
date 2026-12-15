"""Phase 8 tests: SmartRecruiters and Remotive leave (blocked by robots.txt)."""

from sqlmodel import select

from app.db import get_engine, init_db
from app.models import Application, Job
from app.scrapers import get_registered_sources


def test_removed_sources_not_registered():
    names = {s.name for s in get_registered_sources()}
    assert "smartrecruiters" not in names
    assert "remotive" not in names


def _job(source: str, ext: str, **kw) -> Job:
    return Job(source=source, external_id=ext, url=f"https://x.test/{source}/{ext}", title="Dev", company="Empresa", content_hash=f"h{ext}", **kw)


def test_migration_closes_open_jobs_of_removed_sources(db_session):
    plain = _job("smartrecruiters", "1")
    fav = _job("smartrecruiters", "2", is_favorite=True)
    applied = _job("smartrecruiters", "3")
    rem = _job("remotive", "4")
    gh = _job("greenhouse", "stone:5")
    db_session.add_all([plain, fav, applied, rem, gh])
    db_session.commit()
    db_session.add(Application(job_id=applied.id))
    db_session.commit()

    init_db(get_engine())
    db_session.expire_all()
    status = {j.external_id: j.status for j in db_session.exec(select(Job)).all()}
    assert status == {
        "1": "provavelmente_encerrada",
        "2": "aberta",
        "3": "aberta",
        "4": "provavelmente_encerrada",
        "stone:5": "aberta",
    }

    init_db(get_engine())
    db_session.expire_all()
    assert {j.external_id: j.status for j in db_session.exec(select(Job)).all()} == status
