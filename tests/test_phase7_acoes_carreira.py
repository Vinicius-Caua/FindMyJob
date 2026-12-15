"""Fase 7 (7.4): mensagem para recrutador e preparação de entrevista."""

from typing import List, Type, TypeVar

import pytest
from pydantic import BaseModel, ValidationError
from sqlmodel import select

from app.config import get_settings
from app.daos import job_dao, llm_dao, profile_dao
from app.llm.client import LLMClient, LLMResult
from app.llm.schemas import (
    CareerBriefSchema,
    GapTalk,
    InterviewPrepSchema,
    InterviewQuestion,
    JobAnalysisSchema,
    RecruiterMessageSchema,
    StarStory,
)
from app.models import CareerOutput, JobAnalysis, LLMCall
from app.scrapers.base import RawJob, normalize_raw_job
from app.services import analysis_service, career_service, profile_service

T = TypeVar("T", bound=BaseModel)


def _brief() -> CareerBriefSchema:
    return CareerBriefSchema(
        destaques=["Reduziu o tempo de build em 40%"],
        stack=["Python", "SQL"],
        historias=[
            StarStory(titulo="Migração", situacao="s", tarefa="t", acao="a", resultado="r")
        ],
        pontos_fortes=["Resolução de problemas"],
    )


def _analysis(resumo: str = "Backend engineer role") -> JobAnalysisSchema:
    return JobAnalysisSchema(
        resumo=[resumo],
        requisitos_obrigatorios=[],
        requisitos_desejaveis=[],
        compatibilidade=70,
        chance="media",
        justificativa="ok",
        lacunas=["Kubernetes"],
        dicas=[],
    )


def _interview() -> InterviewPrepSchema:
    return InterviewPrepSchema(
        perguntas=[InterviewQuestion(pergunta=f"P{i}", historia="Migração", roteiro="x") for i in range(6)],
        lacunas=[GapTalk(lacuna="Kubernetes", como_falar="Estudando")],
        perguntas_para_empresa=["a", "b", "c"],
    )


class _FakeLLM(LLMClient):
    def __init__(self):
        self.prompts: List[str] = []

    def generate_structured(
        self, prompt: str, response_schema: Type[T], max_output_tokens: int = 1200, temperature: float = 0.2
    ) -> LLMResult:
        self.prompts.append(prompt)
        if response_schema is CareerBriefSchema:
            parsed = _brief()
        elif response_schema is RecruiterMessageSchema:
            parsed = RecruiterMessageSchema(assunto="Olá", mensagem="Mensagem curta")
        else:
            parsed = _interview()
        return LLMResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="gemini-3.5-flash-lite",
            input_tokens=100,
            output_tokens=50,
            latency_ms=10,
        )

    def list_models(self) -> List[str]:
        return ["gemini-3.5-flash-lite"]


def _job(session, title="Backend Engineer", desc="DESCRICAO_BRUTA_123"):
    job, _ = job_dao.upsert_job(
        session,
        normalize_raw_job(
            RawJob(source="gupy", external_id=title, url="https://ex.com/" + title, title=title, company="Acme", description=desc)
        ),
    )
    return job


def _add_analysis(session, job, analysis=None):
    return llm_dao.save_analysis(
        session,
        JobAnalysis(
            job_id=job.id,
            profile_hash=profile_service.compute_profile_hash(profile_dao.get_or_create_profile(session)),
            prompt_version=analysis_service.ANALYZE_PROMPT_VERSION,
            result_json=(analysis or _analysis()).model_dump_json(),
        ),
    )


def _set_context(session, text_value="Trabalhei com Python."):
    p = profile_dao.get_or_create_profile(session)
    p.career_context = text_value
    profile_dao.save_profile(session, p)


def test_actions_hidden_without_context_or_analysis(client, db_session):
    job = _job(db_session)
    assert "Mensagem para recrutador" not in client.get(f"/jobs/{job.id}").text
    _set_context(db_session)
    assert "Mensagem para recrutador" not in client.get(f"/jobs/{job.id}").text
    _add_analysis(db_session, job)
    html = client.get(f"/jobs/{job.id}").text
    assert "Mensagem para recrutador" in html and "Preparar entrevista" in html
    # também logo após a análise via HTMX (cache)
    html2 = client.get(f"/jobs/{job.id}/analysis").text
    assert "Mensagem para recrutador" in html2 and "Preparar entrevista" in html2


def test_recruiter_message_uses_brief_and_analysis_not_raw_description(db_session):
    job = _job(db_session)
    _add_analysis(db_session, job)
    _set_context(db_session)
    fake = _FakeLLM()
    out = career_service.generate_recruiter_message(db_session, job.id, llm_client=fake)
    assert out.result is not None and out.result.assunto == "Olá"
    assert len(fake.prompts) == 2
    action_prompt = fake.prompts[1]
    assert "DESCRICAO_BRUTA_123" not in action_prompt
    assert _brief().model_dump_json() in action_prompt
    assert _analysis().model_dump_json() in action_prompt
    row = db_session.exec(select(CareerOutput)).one()
    assert row.kind == "recruiter_message"
    types = [c.call_type for c in db_session.exec(select(LLMCall)).all()]
    assert "recruiter_message" in types


def test_recruiter_message_language_follows_job(db_session):
    job = _job(db_session)
    _add_analysis(db_session, job)
    _set_context(db_session)
    fake = _FakeLLM()
    career_service.generate_recruiter_message(db_session, job.id, llm_client=fake)
    assert "English" in fake.prompts[1]


def test_action_cached_by_brief_and_analysis(db_session):
    job = _job(db_session)
    _add_analysis(db_session, job)
    _set_context(db_session)
    fake = _FakeLLM()
    career_service.generate_interview_prep(db_session, job.id, llm_client=fake)
    n = len(fake.prompts)
    out = career_service.generate_interview_prep(db_session, job.id, llm_client=fake)
    assert out.cache_hit and out.result is not None and len(fake.prompts) == n
    _set_context(db_session, "Contexto totalmente novo.")
    out = career_service.generate_interview_prep(db_session, job.id, llm_client=fake)
    assert not out.cache_hit and len(fake.prompts) == n + 2


def test_action_without_analysis_is_error(db_session):
    job = _job(db_session)
    _set_context(db_session)
    fake = _FakeLLM()
    out = career_service.generate_recruiter_message(db_session, job.id, llm_client=fake)
    assert out.error_message == "Analise a vaga primeiro." and fake.prompts == []


def test_action_blocked_by_quota(client, db_session, monkeypatch):
    job = _job(db_session)
    _add_analysis(db_session, job)
    _set_context(db_session)
    career_service.ensure_career_brief(db_session, llm_client=_FakeLLM())
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "1")
    get_settings.cache_clear()
    llm_dao.log_llm_call(db_session, call_type="analyze_job", model="m", input_tokens=1, output_tokens=1)
    fake = _FakeLLM()
    out = career_service.generate_recruiter_message(db_session, job.id, llm_client=fake)
    assert out.limit_reached is True and out.result is None and fake.prompts == []
    assert "Limite diário" in out.error_message
    html = client.post(f"/jobs/{job.id}/recruiter-message").text
    assert "Limite diário" in html


def test_career_actions_available(db_session):
    job = _job(db_session)
    assert career_service.career_actions_available(db_session, job.id) is False
    _set_context(db_session)
    assert career_service.career_actions_available(db_session, job.id) is False
    _add_analysis(db_session, job)
    assert career_service.career_actions_available(db_session, job.id) is True


def test_interview_prep_schema_limits():
    base = _interview().model_dump()
    with pytest.raises(ValidationError):
        InterviewPrepSchema(**{**base, "perguntas": base["perguntas"][:5]})
    with pytest.raises(ValidationError):
        InterviewPrepSchema(**{**base, "perguntas_para_empresa": ["a", "b", "c", "d"]})


def test_action_schemas_compile_with_google_genai():
    from google.genai import Client, _transformers

    client = Client(api_key="test-key")
    for schema in (RecruiterMessageSchema, InterviewPrepSchema):
        assert _transformers.t_schema(client._api_client, schema).properties


def test_career_buttons_have_indicator_and_shared_disable():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app/templates/partials/job_analysis.html").read_text()
    for path in ("recruiter-message", "interview-prep"):
        tag = src[src.index(f'hx-post="/jobs/{{{{ job_id }}}}/{path}"'):]
        tag = tag[: tag.index("</button>")]
        assert "hx-indicator=" in tag and 'hx-disabled-elt=".career-action-btn"' in tag
        assert "career-action-btn" in tag.split("hx-disabled-elt")[1]

