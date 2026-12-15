"""Fase 7, task 1: faixa de nível no perfil."""

from sqlalchemy import text
from sqlmodel import Session

from app.daos import profile_dao
from app.db import create_sqlite_engine, init_db
from app.models import Job, Profile
from app.services import profile_service, scoring_service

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


def _migrated_range(tmp_path, monkeypatch, seniority):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app.config import get_settings

    get_settings.cache_clear()
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_PROFILE_DDL))
        conn.execute(
            text(
                "INSERT INTO profile VALUES (1,'','','','','','','','',:s,'','[]','[]','[]','[]','','',"
                "'2026-01-01 00:00:00')"
            ),
            {"s": seniority},
        )
    init_db(engine)
    init_db(engine)  # idempotente
    with Session(engine) as session:
        row = session.get(Profile, 1)
        result = (row.seniority_min, row.seniority_max)
    engine.dispose()
    get_settings.cache_clear()
    return result


def test_migration_backfills_range_from_legacy_seniority(tmp_path, monkeypatch):
    assert _migrated_range(tmp_path, monkeypatch, "transicao_de_carreira") == (
        "transicao_de_carreira",
        "junior",
    )
    (tmp_path / "old.db").unlink()
    assert _migrated_range(tmp_path, monkeypatch, "pleno") == ("pleno", "pleno")


def test_profile_form_saves_range_and_swaps_inverted(client, db_session):
    resp = client.post(
        "/profile",
        data={"seniority_min": "pleno", "seniority_max": "junior"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    db_session.expire_all()
    p = profile_dao.get_or_create_profile(db_session)
    assert (p.seniority_min, p.seniority_max) == ("junior", "pleno")
    assert p.seniority == "junior"


def test_profile_form_legacy_seniority_fallback(client, db_session):
    client.post("/profile", data={"seniority": "senior"}, follow_redirects=False)
    db_session.expire_all()
    p = profile_dao.get_or_create_profile(db_session)
    assert (p.seniority_min, p.seniority_max) == ("senior", "senior")
    client.post("/profile", data={"seniority": "transicao_de_carreira"}, follow_redirects=False)
    db_session.expire_all()
    p = profile_dao.get_or_create_profile(db_session)
    assert (p.seniority_min, p.seniority_max) == ("transicao_de_carreira", "junior")


def _job(seniority):
    return Job(
        source="t",
        external_id=seniority,
        url="http://x/" + seniority,
        title="Desenvolvedor",
        seniority=seniority,
        content_hash=seniority,
    )


def _delta(profile, level):
    base, _ = scoring_service.score_job(_job("nao_informado"), profile)
    got, _ = scoring_service.score_job(_job(level), profile)
    return got - base


def test_score_range_deltas():
    p = Profile(seniority="junior", seniority_min="junior", seniority_max="pleno")
    assert _delta(p, "junior") == 15 and _delta(p, "pleno") == 15
    assert _delta(p, "estagio") == 8
    assert _delta(p, "senior") == -15
    p = Profile(seniority="estagio", seniority_min="estagio", seniority_max="junior")
    assert _delta(p, "senior") == -35
    assert _delta(p, "pleno") == -15


def test_compact_profile_shows_range():
    p = Profile(seniority="junior", seniority_min="junior", seniority_max="pleno")
    assert "Seniority: junior a pleno" in profile_service.build_compact_profile(p)
    p = Profile(seniority="pleno", seniority_min="pleno", seniority_max="pleno")
    assert "Seniority: pleno\n" in profile_service.build_compact_profile(p)
