"""Phase 3 tests: Gemini client retry, cache, daily limit, zero-PII enforcement, and usage UI."""

from types import SimpleNamespace
from typing import List, Type, TypeVar

from pydantic import BaseModel

from app.config import get_settings
from app.daos import job_dao, llm_dao
from app.llm.client import LLMClient, LLMResult, LLMTransientError
from app.llm.gemini import GeminiClient
from app.llm.schemas import JobAnalysisSchema, RequirementMatch
from app.scrapers.base import RawJob, normalize_raw_job
from app.services import analysis_service, profile_service

T = TypeVar("T", bound=BaseModel)


class _FakeLLMClient(LLMClient):
    def __init__(self):
        self.prompts: List[str] = []

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        max_output_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> LLMResult:
        self.prompts.append(prompt)
        parsed = JobAnalysisSchema(
            resumo=["Vaga backend Python", "Equipe ágil"],
            requisitos_obrigatorios=[
                RequirementMatch(requisito="Python", atende="sim", detalhe="Domina Python"),
                RequirementMatch(requisito="Kubernetes", atende="nao", detalhe="Sem experiência"),
            ],
            requisitos_desejaveis=[
                RequirementMatch(requisito="Docker", atende="parcial", detalhe="Conhecimento básico"),
            ],
            compatibilidade=76,
            chance="media",
            justificativa="Bom alinhamento em Python e SQL, faltando experiência prática em Kubernetes.",
            lacunas=["Kubernetes em produção"],
            dicas=["Destacar projetos FastAPI com Docker"],
        )
        return LLMResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="gemini-3.5-flash-lite",
            input_tokens=320,
            output_tokens=140,
            latency_ms=210,
        )

    def list_models(self) -> List[str]:
        return ["gemini-3.5-flash-lite"]


def test_analysis_cache_zero_pii_and_truncation(db_session):
    profile_service.update_profile_from_form(
        db_session,
        {
            "name": "Ana Beatriz Oliveira",
            "email": "ana.oliveira@email.com",
            "phone": "(11) 91234-5678",
            "city": "São Paulo",
            "state": "SP",
            "linkedin": "https://linkedin.com/in/anabeatriz",
            "github": "https://github.com/anabeatriz",
            "portfolio": "https://anabeatriz.dev",
            "seniority": "junior",
            "about_me": "Contato ana.oliveira@email.com, meu nome é Ana Beatriz Oliveira e busco vaga Python.",
            "tags_interest": "Python, FastAPI, SQL",
        },
    )
    long_desc = "<p>Sobre a Gupy: texto genérico repetido.</p>\n\n" + ("Python FastAPI SQL Docker. " * 400)
    job = normalize_raw_job(
        RawJob(
            source="gupy",
            external_id="a1",
            url="https://example.com/v1",
            title="Dev Python Júnior",
            company="Empresa Segura",
            location="São Paulo, SP",
            description=long_desc,
        )
    )
    saved_job, _ = job_dao.upsert_job(db_session, job)

    fake = _FakeLLMClient()
    first = analysis_service.analyze_job(db_session, saved_job.id, llm_client=fake)
    assert first.analysis is not None
    assert first.cache_hit is False
    assert len(fake.prompts) == 1

    # Verify zero PII and description truncation
    sent_prompt = fake.prompts[0]
    for pii in [
        "Ana Beatriz",
        "Oliveira",
        "ana.oliveira@email.com",
        "91234-5678",
        "linkedin.com",
        "github.com",
        "anabeatriz.dev",
    ]:
        assert pii not in sent_prompt
    assert len(sent_prompt) < 7500

    # Second call must hit cache without calling fake LLM
    second = analysis_service.analyze_job(db_session, saved_job.id, llm_client=fake)
    assert second.cache_hit is True
    assert second.analysis is not None
    assert second.analysis.compatibilidade == 76
    assert len(fake.prompts) == 1

    # Changing profile invalidates cache
    profile_service.update_profile_from_form(
        db_session,
        {"name": "Ana Beatriz Oliveira", "seniority": "estagio", "tags_interest": "Python, Django"},
    )
    third = analysis_service.analyze_job(db_session, saved_job.id, llm_client=fake)
    assert third.cache_hit is False
    assert len(fake.prompts) == 2

    metrics = llm_dao.get_usage_metrics(db_session)
    assert metrics["today_real_calls"] == 2
    assert metrics["today_cache_hits"] == 1


def test_daily_limit_blocks_llm_and_usage_page_renders(client, db_session, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "1")
    get_settings.cache_clear()

    j1, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(RawJob(source="gupy", external_id="l1", url="https://ex.com/1", title="Vaga 1", description="Python")),
    )
    j2, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(RawJob(source="gupy", external_id="l2", url="https://ex.com/2", title="Vaga 2", description="Python")),
    )
    fake = _FakeLLMClient()
    r1 = analysis_service.analyze_job(db_session, j1.id, llm_client=fake)
    assert r1.analysis is not None

    r2 = analysis_service.analyze_job(db_session, j2.id, llm_client=fake)
    assert r2.limit_reached is True
    assert r2.analysis is None
    assert len(fake.prompts) == 1

    usage_resp = client.get("/usage")
    assert usage_resp.status_code == 200
    assert "Economia de Tokens" in usage_resp.text
    assert "320" in usage_resp.text


def test_gemini_client_retry_on_429_and_5xx():
    attempts = {"n": 0}

    class _FakeModels:
        def generate_content(self, **_kwargs):
            attempts["n"] += 1
            if attempts["n"] < 3:
                err = RuntimeError("429 RESOURCE_EXHAUSTED")
                err.code = 429  # type: ignore[attr-defined]
                raise err
            return SimpleNamespace(
                text='{"markdown": "## Resumo\\n- Python"}',
                parsed=None,
                usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=20),
            )

    from app.llm.schemas import OrganizedCVSchema

    gc = GeminiClient(api_key="fake-key", model="gemini-3.5-flash-lite", max_retries=3, sleep_fn=lambda _s: None)
    gc._client = SimpleNamespace(models=_FakeModels())  # type: ignore[assignment]
    res = gc.generate_structured("prompt", OrganizedCVSchema)
    assert attempts["n"] == 3
    assert res.input_tokens == 50
    assert res.output_tokens == 20

    # Exhausting 3 attempts raises LLMTransientError
    class _Always503Models:
        def generate_content(self, **_kwargs):
            err = RuntimeError("503 Service Unavailable")
            err.code = 503  # type: ignore[attr-defined]
            raise err

    gc._client = SimpleNamespace(models=_Always503Models())  # type: ignore[assignment]
    try:
        gc.generate_structured("prompt", OrganizedCVSchema)
        assert False, "Expected LLMTransientError"
    except LLMTransientError:
        pass


def test_header_quota_widget_token_limit_and_reset_timers(client, db_session, monkeypatch):
    from datetime import datetime, timezone
    from app.services import usage_service

    # Without GEMINI_API_KEY, widget still renders transparently with configured budget
    widget_unconf = client.get("/usage/header-widget")
    assert widget_unconf.status_code == 200
    assert "250k livres" in widget_unconf.text
    assert "sem chave .env" in widget_unconf.text
    assert "Renova limite local" in widget_unconf.text
    assert "Renova cota Google AI Studio" in widget_unconf.text

    # With key + token limit configured
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "10")
    monkeypatch.setenv("LLM_DAILY_TOKEN_LIMIT", "400")
    get_settings.cache_clear()

    # 100% free -> ok ("Saudável")
    q_ok = usage_service.get_quota_status(db_session)
    assert q_ok.status_level == "ok"
    assert q_ok.thermometer_label == "Saudável"

    j1, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(RawJob(source="gupy", external_id="tk1", url="https://ex.com/tk1", title="Dev 1", description="Python")),
    )
    j2, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(RawJob(source="gupy", external_id="tk2", url="https://ex.com/tk2", title="Dev 2", description="Python")),
    )
    fake = _FakeLLMClient()  # uses 320 + 140 = 460 tokens
    res1 = analysis_service.analyze_job(db_session, j1.id, llm_client=fake)
    assert res1.analysis is not None

    # Token limit (400) exceeded by 460 tokens -> next call blocked
    res2 = analysis_service.analyze_job(db_session, j2.id, llm_client=fake)
    assert res2.limit_reached is True
    assert "tokens" in res2.error_message.lower()

    quota = usage_service.get_quota_status(
        db_session,
        now_utc=datetime(2026, 12, 10, 18, 0, 0, tzinfo=timezone.utc),
    )
    assert quota.api_key_configured is True
    assert quota.tokens_used == 460
    assert quota.tokens_remaining == 0
    assert quota.calls_used == 1
    assert quota.calls_remaining == 9
    assert quota.local_reset_seconds > 0
    assert quota.google_reset_seconds > 0
    assert quota.status_level == "exhausted"
    assert quota.thermometer_label == "Esgotado"

    # Test warning (orange) and danger (red) thermometer thresholds
    monkeypatch.setenv("LLM_DAILY_TOKEN_LIMIT", "700")  # 240/700 = 34.3% -> warning
    get_settings.cache_clear()
    q_warn = usage_service.get_quota_status(db_session)
    assert q_warn.status_level == "warning"
    assert q_warn.thermometer_label == "Atenção"

    monkeypatch.setenv("LLM_DAILY_TOKEN_LIMIT", "520")  # 60/520 = 11.5% -> danger
    get_settings.cache_clear()
    q_danger = usage_service.get_quota_status(db_session)
    assert q_danger.status_level == "danger"
    assert q_danger.thermometer_label == "Quase acabando"

    widget_conf = client.get("/usage/header-widget")
    assert widget_conf.status_code == 200
    assert "Chave ativa" in widget_conf.text
    assert "Quase acabando" in widget_conf.text
    assert "60 / 520" in widget_conf.text

    # Cached analysis endpoint sets HX-Trigger: quota-updated
    resp_hx = client.get(f"/jobs/{j1.id}/analysis")
    assert resp_hx.status_code == 200
    assert resp_hx.headers.get("HX-Trigger") == "quota-updated"


def test_all_llm_schemas_compile_with_google_genai():
    from google.genai import Client, _transformers
    from app.llm.schemas import OrganizedCVSchema, TailoredCVSchema

    client = Client(api_key="test-key")
    for schema_cls in (JobAnalysisSchema, OrganizedCVSchema, TailoredCVSchema):
        compiled = _transformers.t_schema(client._api_client, schema_cls)
        assert compiled is not None
        assert compiled.properties


def test_job_detail_click_only_ai_and_company_channels(client, db_session):
    from app.services import scraper_service

    job, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(
            RawJob(
                source="programathor",
                external_id="ch-1",
                url="https://programathor.com.br/jobs/555",
                title="Analista de Dados Júnior",
                company="DadosTech",
                description=(
                    "Texto curto da vaga. Conheça nossos canais: "
                    "https://www.linkedin.com/company/dadostech e "
                    "https://instagram.com/dadostech e "
                    "https://dadostech.com.br/carreiras"
                ),
            )
        ),
    )

    channels = scraper_service.extract_company_channels(job)
    labels = [c["label"] for c in channels["found"]]
    assert "LinkedIn" in labels
    assert "Instagram" in labels
    assert "Site / Canal oficial" in labels
    # Glassdoor wasn't in text, so a search shortcut is provided
    assert any("Glassdoor" in s["label"] for s in channels["search_links"])

    # Opening job detail does NOT auto-trigger AI on load; shows click-only button
    detail = client.get(f"/jobs/{job.id}")
    assert detail.status_code == 200
    assert 'hx-trigger="load"' not in detail.text
    assert "Analisar e resumir vaga com IA" in detail.text
    assert "Redes Sociais &amp; Canais da Empresa" in detail.text
    assert "https://instagram.com/dadostech" in detail.text

    # After cached analysis exists, opening detail shows cached result directly
    fake = _FakeLLMClient()
    analysis_service.analyze_job(db_session, job.id, llm_client=fake)
    detail_cached = client.get(f"/jobs/{job.id}")
    assert detail_cached.status_code == 200
    assert "Em cache (0 tokens gastos)" in detail_cached.text


