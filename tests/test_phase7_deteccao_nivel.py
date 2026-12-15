"""Fase 7, task 2: detecção de nível, dica da fonte e reclassificação."""

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.daos import job_dao
from app.db import create_sqlite_engine, init_db
from app.models import Job
from app.scrapers.base import RawJob, detect_seniority, normalize_raw_job


@pytest.mark.parametrize("hint,title,body,expected", [
    ("", "Desenvolvedor Backend Jr", "", "junior"),
    ("", "Jr. Developer", "", "junior"),
    ("", "Software Engineer I", "", "junior"),
    ("", "Software Engineer II", "", "pleno"),
    ("", "Software Engineer III", "", "senior"),
    ("", "Associate Software Engineer", "", "junior"),
    ("", "Jovem Aprendiz TI", "", "estagio"),
    ("", "Suporte de TI", "", "nao_informado"),
    ("", "Desenvolvedor Python", "You will be leading initiatives", "nao_informado"),
    ("", "Analista de Dados", "especialista em atendimento ao cliente", "nao_informado"),
    ("", "Analista de Dados", "Buscamos pessoa para vaga júnior", "junior"),
    ("", "Backend Developer", "3+ years of experience with Python", "pleno"),
    ("", "Backend Developer", "1 ano de experiência", "junior"),
    ("", "Desenvolvedor", "5 anos de experiência em Java", "senior"),
    ("Mid-Level", "Engineer", "", "pleno"),
    ("", "Engenheiro de Dados Especialista", "", "senior"),
    ("", "Senior Software Engineer II", "", "senior"),
    ("", "Staff Engineer II", "", "senior"),
    ("", "Programa de Estágios 2027", "", "estagio"),
    ("", "Estagiários de TI", "", "estagio"),
    ("Mid-Senior level", "Engineer", "", "senior"),
    ("", "Senior Associate", "", "senior"),
    ("", "Backend Developer", "1-3 years of experience", "junior"),
    ("", "Desenvolvedor", "1 a 3 anos de experiência", "junior"),
    ("", "Desenvolvedor", "mais de 20 anos de experiência no mercado", "nao_informado"),
    ("", "Account Manager", "", "senior"),
    ("", "Gerente de Contas Júnior", "", "junior"),
    ("", "Engineering Manager II", "", "senior"),
    ("", "Head of Engineering", "", "senior"),
    ("", "Coordenadora de TI", "", "senior"),
    ("", "Arquiteto de Soluções", "", "senior"),
    ("", "Solutions Architect", "", "senior"),
    ("", "Desenvolvedor Python", "reporting to the engineering manager", "nao_informado"),
    ("", "Headless CMS Developer", "", "nao_informado"),
])
def test_detect_seniority(hint, title, body, expected):
    assert detect_seniority(hint, title, body) == expected


def _raw(**kw):
    base = dict(source="s", external_id="1", url="https://x.com/1", title="Engineer", company="Acme")
    base.update(kw)
    return RawJob(**base)


def test_upsert_recomputes_wrong_seniority(db_session):
    wrong = normalize_raw_job(_raw())
    wrong.seniority = "senior"
    job_dao.upsert_job(db_session, wrong)

    again = normalize_raw_job(_raw(seniority="junior"))
    saved, is_new = job_dao.upsert_job(db_session, again)

    assert not is_new
    assert saved.seniority == "junior"
    assert saved.seniority_hint == "junior"


def test_normalize_keeps_source_hint():
    assert normalize_raw_job(_raw(seniority="Entry level")).seniority_hint == "Entry level"


OLD_JOB_DDL = """
CREATE TABLE job (
    id INTEGER NOT NULL PRIMARY KEY,
    source VARCHAR NOT NULL,
    external_id VARCHAR NOT NULL,
    url VARCHAR NOT NULL,
    apply_url VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    company VARCHAR NOT NULL,
    region VARCHAR NOT NULL,
    state VARCHAR NOT NULL,
    city VARCHAR NOT NULL,
    location VARCHAR NOT NULL,
    work_mode VARCHAR NOT NULL,
    seniority VARCHAR NOT NULL,
    description VARCHAR NOT NULL,
    salary VARCHAR,
    published_at DATETIME,
    first_seen_at DATETIME NOT NULL,
    last_seen_at DATETIME NOT NULL,
    missed_runs INTEGER NOT NULL,
    status VARCHAR NOT NULL,
    content_hash VARCHAR NOT NULL,
    local_score INTEGER NOT NULL,
    matched_tags_json VARCHAR NOT NULL,
    is_manual BOOLEAN NOT NULL,
    is_favorite BOOLEAN NOT NULL,
    favorited_at DATETIME,
    CONSTRAINT uq_job_source_external UNIQUE (source, external_id)
)
"""

OLD_FTS_DDL = """
CREATE VIRTUAL TABLE job_fts USING fts5(
    title, company, description, content='job', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
)
"""
OLD_FTS_TRIGGER = """
CREATE TRIGGER job_ai AFTER INSERT ON job BEGIN
    INSERT INTO job_fts(rowid, title, company, description)
    VALUES (new.id, new.title, new.company, new.description);
END
"""


def test_migration_reclassifies_all_jobs_once(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app.config import get_settings

    get_settings.cache_clear()
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_JOB_DDL))
        # Como num banco real: o índice FTS já existe e acompanha os inserts
        conn.execute(text(OLD_FTS_DDL))
        conn.execute(text(OLD_FTS_TRIGGER))
        for i, (title, sen) in enumerate(
            [("Desenvolvedor Jr", "senior"), ("Software Engineer II", "nao_informado")], start=1
        ):
            conn.execute(
                text(
                    "INSERT INTO job (id, source, external_id, url, apply_url, title, company, region, state,"
                    " city, location, work_mode, seniority, description, first_seen_at, last_seen_at,"
                    " missed_runs, status, content_hash, local_score, matched_tags_json, is_manual,"
                    " is_favorite) VALUES (:i, 's', :e, :u, '', :t, 'Acme', 'brasil', '', '', '', 'remoto',"
                    " :s, '', '2026-01-01', '2026-01-01', 0, 'aberta', :h, 0, '[]', 0, 0)"
                ),
                {"i": i, "e": str(i), "u": f"https://x.com/{i}", "t": title, "s": sen, "h": f"h{i}"},
            )

    init_db(engine)

    with Session(engine) as s:
        jobs = {j.title: j for j in s.exec(select(Job)).all()}
    assert jobs["Desenvolvedor Jr"].seniority == "junior"
    assert jobs["Software Engineer II"].seniority == "pleno"
    assert all(j.local_score > 0 for j in jobs.values())

    # segunda abertura não reclassifica de novo
    with Session(engine) as s:
        j = s.exec(select(Job).where(Job.title == "Desenvolvedor Jr")).one()
        j.seniority = "senior"
        s.add(j)
        s.commit()
    init_db(engine)
    with Session(engine) as s:
        assert s.exec(select(Job).where(Job.title == "Desenvolvedor Jr")).one().seniority == "senior"
    engine.dispose()
    get_settings.cache_clear()


def test_long_hint_keeps_level_across_upserts(db_session):
    hint = "[Remoto] Desenvolvedor Backend Python na Empresa de Pagamentos Pleno"
    assert len(hint) > 60
    raw = _raw(title="Desenvolvedor Backend Python", seniority=hint)
    first, is_new = job_dao.upsert_job(db_session, normalize_raw_job(raw))
    assert is_new and first.seniority == "pleno"
    second, is_new = job_dao.upsert_job(db_session, normalize_raw_job(raw))
    assert not is_new and second.seniority == "pleno"
