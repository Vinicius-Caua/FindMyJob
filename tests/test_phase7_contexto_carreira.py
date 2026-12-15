"""Fase 7 (7.4): contexto de carreira e resumo gerado uma única vez."""

import json
from typing import List, Type, TypeVar

from pydantic import BaseModel
from sqlalchemy import text
from sqlmodel import Session, select

from app.config import get_settings
from app.daos import llm_dao, profile_dao
from app.db import create_sqlite_engine, init_db
from app.llm.client import LLMClient, LLMResult
from app.llm.schemas import CareerBriefSchema, StarStory
from app.models import LLMCall, Profile
from app.services import career_service

T = TypeVar("T", bound=BaseModel)


def _brief() -> CareerBriefSchema:
    return CareerBriefSchema(
        destaques=["Reduziu o tempo de build em 40%"],
        stack=["Python", "SQL"],
        historias=[
            StarStory(
                titulo="Migração",
                situacao="Sistema legado lento",
                tarefa="Migrar para nova base",
                acao="Planejei e executei a migração",
                resultado="Consultas 3x mais rápidas",
            )
        ],
        pontos_fortes=["Resolução de problemas"],
    )


class _FakeLLM(LLMClient):
    def __init__(self):
        self.prompts: List[str] = []

    def generate_structured(
        self, prompt: str, response_schema: Type[T], max_output_tokens: int = 1200, temperature: float = 0.2
    ) -> LLMResult:
        self.prompts.append(prompt)
        parsed = _brief()
        return LLMResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="gemini-3.5-flash-lite",
            input_tokens=500,
            output_tokens=300,
            latency_ms=100,
        )

    def list_models(self) -> List[str]:
        return ["gemini-3.5-flash-lite"]


def _set_context(session, text_value: str, **extra):
    p = profile_dao.get_or_create_profile(session)
    p.career_context = text_value
    for k, v in extra.items():
        setattr(p, k, v)
    profile_dao.save_profile(session, p)
    return p


def test_context_saved_truncated_and_brief_reset_on_change(client, db_session):
    client.post("/profile", data={"name": "Ana", "career_context": "x" * 16000}, follow_redirects=False)
    db_session.expire_all()
    p = profile_dao.get_or_create_profile(db_session)
    assert len(p.career_context) == 15000

    p.career_brief_json = _brief().model_dump_json()
    p.career_brief_hash = career_service.context_hash(p.career_context)
    profile_dao.save_profile(db_session, p)

    client.post("/profile", data={"name": "Ana", "career_context": "x" * 16000}, follow_redirects=False)
    db_session.expire_all()
    p = profile_dao.get_or_create_profile(db_session)
    assert p.career_brief_json != ""

    client.post("/profile", data={"name": "Ana", "career_context": "outro texto"}, follow_redirects=False)
    db_session.expire_all()
    p = profile_dao.get_or_create_profile(db_session)
    assert p.career_context == "outro texto"
    assert p.career_brief_json == ""
    assert p.career_brief_hash == career_service.context_hash("outro texto")


def test_profile_page_has_context_field_and_warning(client):
    html = client.get("/profile").text
    assert 'name="career_context"' in html
    assert 'maxlength="15000"' in html
    assert (
        "Não cole nomes internos de sistemas, dados de clientes ou de colegas. "
        "No plano gratuito, o Google pode usar o que é enviado ao Gemini"
    ) in html


def test_context_hash_ignores_edge_whitespace():
    assert career_service.context_hash("  abc \n") == career_service.context_hash("abc")
    assert len(career_service.context_hash("abc")) == 16


def test_brief_generated_once_and_cached(db_session):
    _set_context(db_session, "Trabalhei com Python e reduzi custos em 40%.")
    fake = _FakeLLM()
    first = career_service.ensure_career_brief(db_session, llm_client=fake)
    assert first.brief is not None and not first.cache_hit
    out = career_service.ensure_career_brief(db_session, llm_client=fake)
    assert out.cache_hit and out.brief is not None and len(fake.prompts) == 1
    assert out.brief.stack == ["Python", "SQL"]
    calls = [(c.call_type, c.cache_hit) for c in db_session.exec(select(LLMCall)).all()]
    assert calls == [("career_brief", False), ("career_brief", True)]


def test_brief_prompt_has_no_contact_data(db_session):
    _set_context(
        db_session,
        "Contato ana@email.com ou (11) 91234-5678. Liderei migração.",
        name="Ana Oliveira",
        email="ana@email.com",
        phone="(11) 91234-5678",
    )
    fake = _FakeLLM()
    career_service.ensure_career_brief(db_session, llm_client=fake)
    assert len(fake.prompts) == 1
    assert "ana@email.com" not in fake.prompts[0]
    assert "91234-5678" not in fake.prompts[0]
    assert "Liderei migração" in fake.prompts[0]


def test_brief_respects_daily_quota(db_session, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "1")
    get_settings.cache_clear()
    llm_dao.log_llm_call(db_session, call_type="analyze_job", model="m", input_tokens=1, output_tokens=1)
    _set_context(db_session, "Texto de carreira")
    fake = _FakeLLM()
    out = career_service.ensure_career_brief(db_session, llm_client=fake)
    assert out.limit_reached is True
    assert out.brief is None
    assert fake.prompts == []


def test_brief_needs_api_key_without_client(db_session):
    _set_context(db_session, "Texto de carreira")
    out = career_service.ensure_career_brief(db_session)
    assert out.needs_api_key is True and out.brief is None


def test_brief_without_context_is_error_without_call(db_session):
    fake = _FakeLLM()
    out = career_service.ensure_career_brief(db_session, llm_client=fake)
    assert out.brief is None and out.error_message and fake.prompts == []


def test_whitespace_context_counts_as_empty():
    assert career_service.has_career_context(Profile(career_context="   \n ")) is False
    assert career_service.has_career_context(Profile(career_context=" oi ")) is True


def test_career_schema_compiles_with_google_genai():
    from google.genai import Client, _transformers

    client = Client(api_key="test-key")
    compiled = _transformers.t_schema(client._api_client, CareerBriefSchema)
    assert compiled is not None
    assert compiled.properties


def test_migration_adds_career_columns_on_old_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    db_file = tmp_path / "old.db"
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE profile (id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', "
                "email TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '', "
                "state TEXT NOT NULL DEFAULT '', linkedin TEXT NOT NULL DEFAULT '', github TEXT NOT NULL DEFAULT '', "
                "portfolio TEXT NOT NULL DEFAULT '', seniority TEXT NOT NULL DEFAULT 'junior', "
                "about_me TEXT NOT NULL DEFAULT '', tags_interest_json TEXT NOT NULL DEFAULT '[]', "
                "tags_avoid_json TEXT NOT NULL DEFAULT '[]', work_modes_json TEXT NOT NULL DEFAULT '[]', "
                "accepted_locations_json TEXT NOT NULL DEFAULT '[]', languages TEXT NOT NULL DEFAULT '', "
                "salary_expectation TEXT, updated_at DATETIME)"
            )
        )
        conn.execute(text("INSERT INTO profile (id, name, about_me) VALUES (1, 'Ana', 'Meu CV')"))
    init_db(engine)
    init_db(engine)  # idempotente
    with Session(engine) as s:
        p = profile_dao.get_or_create_profile(s)
        assert p.career_context == ""
        assert p.career_brief_json == "" and p.career_brief_hash == ""
        assert p.name == "Ana" and p.about_me == "Meu CV"
    engine.dispose()
    get_settings.cache_clear()
