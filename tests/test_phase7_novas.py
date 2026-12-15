"""Fase 7, task 5: novas desde a última visita."""

from datetime import timedelta

from sqlalchemy import text
from sqlmodel import Session

from app.daos import job_dao, profile_dao
from app.db import create_sqlite_engine, init_db
from app.models import Job, Profile, utc_now
from app.services.profile_service import register_jobs_visit

OLD_PROFILE_DDL = """
CREATE TABLE profile (
    id INTEGER NOT NULL PRIMARY KEY,
    name VARCHAR NOT NULL,
    email VARCHAR NOT NULL,
    phone VARCHAR NOT NULL,
    city VARCHAR NOT NULL,
    state VARCHAR NOT NULL,
    linkedin VARCHAR NOT NULL,
    github VARCHAR NOT NULL,
    portfolio VARCHAR NOT NULL,
    seniority VARCHAR NOT NULL,
    seniority_min VARCHAR NOT NULL,
    seniority_max VARCHAR NOT NULL,
    about_me VARCHAR NOT NULL,
    tags_interest_json VARCHAR NOT NULL,
    tags_avoid_json VARCHAR NOT NULL,
    work_modes_json VARCHAR NOT NULL,
    accepted_locations_json VARCHAR NOT NULL,
    languages VARCHAR NOT NULL,
    salary_expectation VARCHAR,
    updated_at DATETIME NOT NULL
)
"""


def _job(session, ext, title, first_seen, status="aberta"):
    job = Job(
        source="t",
        external_id=ext,
        url=f"https://x/{ext}",
        title=title,
        content_hash=ext,
        first_seen_at=first_seen,
        status=status,
    )
    session.add(job)
    session.commit()
    return job


def _set_previous(session, previous):
    p = profile_dao.get_or_create_profile(session)
    p.jobs_previous_visit_at = previous
    p.jobs_last_visit_at = utc_now()
    session.add(p)
    session.commit()


def test_register_visit_gap_rule(db_session):
    t0 = utc_now()
    p = register_jobs_visit(db_session, now=t0)
    assert p.jobs_last_visit_at == t0 and p.jobs_previous_visit_at is None
    p = register_jobs_visit(db_session, now=t0 + timedelta(minutes=10))
    assert p.jobs_previous_visit_at is None and p.jobs_last_visit_at == t0 + timedelta(minutes=10)
    p = register_jobs_visit(db_session, now=t0 + timedelta(minutes=50))
    assert p.jobs_previous_visit_at == t0 + timedelta(minutes=10)


def test_only_new_uses_previous_visit(client, db_session):
    now = utc_now()
    _job(db_session, "a", "Vaga Alfa", now - timedelta(days=2))
    _job(db_session, "b", "Vaga Beta", now - timedelta(days=5))
    _set_previous(db_session, now - timedelta(days=3))
    resp = client.get("/jobs?only_new=1", headers={"HX-Request": "true"})
    assert "Vaga Alfa" in resp.text
    assert "Vaga Beta" not in resp.text


def test_only_new_without_previous_visit_falls_back_to_24h(db_session):
    now = utc_now()
    _job(db_session, "a", "Vaga Alfa", now - timedelta(hours=2))
    _job(db_session, "b", "Vaga Beta", now - timedelta(days=2))
    jobs, total = job_dao.search_jobs(db_session, only_new=True)
    assert [j.title for j in jobs] == ["Vaga Alfa"] and total == 1


def test_count_new_jobs_only_open(db_session):
    now = utc_now()
    _job(db_session, "a", "A", now - timedelta(days=1))
    _job(db_session, "b", "B", now - timedelta(days=1), status="provavelmente_encerrada")
    _job(db_session, "c", "C", now - timedelta(days=9))
    assert job_dao.count_new_jobs(db_session, now - timedelta(days=3)) == 1


def test_full_page_shows_new_count_and_hx_does_not_roll(client, db_session):
    now = utc_now()
    _job(db_session, "a", "Vaga Alfa", now - timedelta(days=2))
    _job(db_session, "c", "Vaga Gama", now - timedelta(days=1))
    # visita antiga: o acesso de agora rola last -> previous
    p = profile_dao.get_or_create_profile(db_session)
    p.jobs_last_visit_at = now - timedelta(days=3)
    db_session.add(p)
    db_session.commit()

    resp = client.get("/jobs")
    assert "2 vagas novas desde a sua última visita" in resp.text
    assert "/jobs?only_new=1" in resp.text

    db_session.expire_all()
    before = profile_dao.get_or_create_profile(db_session).jobs_last_visit_at
    client.get("/jobs", headers={"HX-Request": "true"})
    db_session.expire_all()
    assert profile_dao.get_or_create_profile(db_session).jobs_last_visit_at == before


def test_no_notice_without_previous_visit(client, db_session):
    _job(db_session, "a", "Vaga Alfa", utc_now())
    resp = client.get("/jobs")
    assert "vagas novas desde a sua última visita" not in resp.text
    assert "Novas desde a última visita" in resp.text


def test_job_detail_does_not_register_visit(client, db_session):
    job = _job(db_session, "a", "Vaga Alfa", utc_now())
    client.get(f"/jobs/{job.id}")
    db_session.expire_all()
    assert profile_dao.get_or_create_profile(db_session).jobs_last_visit_at is None


def test_migration_adds_visit_columns_on_old_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app.config import get_settings

    get_settings.cache_clear()
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_PROFILE_DDL))
        conn.execute(
            text(
                "INSERT INTO profile VALUES (1,'','','','','','','','','junior','junior','junior',"
                "'','[]','[]','[]','[]','','','2026-01-01 00:00:00')"
            )
        )
    init_db(engine)
    init_db(engine)
    with Session(engine) as session:
        row = session.get(Profile, 1)
        assert row.jobs_last_visit_at is None and row.jobs_previous_visit_at is None
    engine.dispose()
    get_settings.cache_clear()


def test_job_seen_exactly_at_previous_visit_is_not_new(db_session):
    prev = utc_now() - timedelta(days=3)
    _job(db_session, "e", "Vaga Exata", prev)
    _job(db_session, "n", "Vaga Nova", prev + timedelta(seconds=1))
    assert job_dao.count_new_jobs(db_session, prev) == 1
    jobs, total = job_dao.search_jobs(db_session, only_new=True, new_since=prev)
    assert [j.title for j in jobs] == ["Vaga Nova"] and total == 1
