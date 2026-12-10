"""AI job analysis and optional CV organization service with caching, daily cap, and zero-PII enforcement."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Optional

from sqlmodel import Session

from app.config import get_settings
from app.daos import job_dao, llm_dao, profile_dao
from app.llm.client import LLMClient
from app.llm.gemini import GeminiClient
from app.llm.schemas import JobAnalysisSchema, OrganizedCVSchema
from app.models import JobAnalysis, Profile
from app.scrapers.base import clean_html_text
from app.services import profile_service, usage_service

ANALYZE_PROMPT_VERSION = "v1"
ORGANIZE_PROMPT_VERSION = "v1"

BOILERPLATE_PATTERNS = [
    r"(?i)sobre a gupy.*?(?=\n\n|\Z)",
    r"(?i)somos uma empresa.*?(?:diversidade|inclus[aã]o).*?(?=\n\n|\Z)",
    r"(?i)venha fazer parte do nosso time!*",
    r"(?i)todos os nossos processos seletivos s[aã]o inclusivos.*",
]


@dataclass
class AnalysisOutcome:
    """Result wrapper returned to controllers/HTMX templates."""

    analysis: Optional[JobAnalysisSchema] = None
    record: Optional[JobAnalysis] = None
    cache_hit: bool = False
    error_message: str = ""
    needs_api_key: bool = False
    limit_reached: bool = False


def load_prompt(filename: str) -> str:
    """Read versioned prompt template from app/prompts/."""
    path = Path(__file__).resolve().parents[1] / "prompts" / filename
    return path.read_text(encoding="utf-8")


def clean_job_description_for_llm(raw_description: str, max_chars: int = 6000) -> str:
    """Strip HTML, collapse repeated whitespace/boilerplate, and cap at ~6000 chars."""
    text = clean_html_text(raw_description)
    for pat in BOILERPLATE_PATTERNS:
        text = re.sub(pat, "", text, flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 3].rstrip() + "..."
    return text


def get_cached_analysis_for_job(session: Session, job_id: int) -> Optional[JobAnalysisSchema]:
    """Return cached analysis matching the current profile hash if present."""
    profile = profile_dao.get_or_create_profile(session)
    p_hash = profile_service.compute_profile_hash(profile)
    cached = llm_dao.get_cached_analysis(session, job_id, p_hash, ANALYZE_PROMPT_VERSION)
    if cached is None:
        return None
    return JobAnalysisSchema.model_validate_json(cached.result_json)


def analyze_job(
    session: Session,
    job_id: int,
    llm_client: Optional[LLMClient] = None,
) -> AnalysisOutcome:
    """Analyze job compatibility using cache first, enforcing daily limits and zero PII."""
    settings = get_settings()
    job = job_dao.get_job_by_id(session, job_id)
    if job is None:
        return AnalysisOutcome(error_message="Vaga não encontrada.")

    profile = profile_dao.get_or_create_profile(session)
    p_hash = profile_service.compute_profile_hash(profile)

    cached = llm_dao.get_cached_analysis(session, job_id, p_hash, ANALYZE_PROMPT_VERSION)
    if cached is not None:
        llm_dao.log_llm_call(
            session,
            call_type="analyze_job",
            model=settings.gemini_model,
            input_tokens=0,
            output_tokens=0,
            cache_hit=True,
        )
        return AnalysisOutcome(
            analysis=JobAnalysisSchema.model_validate_json(cached.result_json),
            record=cached,
            cache_hit=True,
        )

    quota_err = usage_service.check_daily_quota(session)
    if quota_err:
        return AnalysisOutcome(
            limit_reached=True,
            error_message=quota_err,
        )

    if llm_client is None and not settings.gemini_api_key:
        return AnalysisOutcome(
            needs_api_key=True,
            error_message="Chave GEMINI_API_KEY não configurada no .env. Adicione sua chave gratuita do Google AI Studio para habilitar a análise sob demanda.",
        )

    client = llm_client or GeminiClient()
    compact_profile = profile_service.build_compact_profile(profile)
    cleaned_desc = profile_service.sanitize_pii(
        clean_job_description_for_llm(job.description, max_chars=6000),
        profile,
    )
    prompt_tpl = load_prompt(f"analyze_job_{ANALYZE_PROMPT_VERSION}.md")
    replacements = {
        "{compact_profile}": compact_profile,
        "{title}": job.title,
        "{company}": job.company or "Não informada",
        "{location}": job.location or job.region,
        "{work_mode}": job.work_mode,
        "{seniority}": job.seniority,
        "{description}": cleaned_desc or "Descrição curta não disponível.",
    }
    prompt = prompt_tpl
    for k, v in replacements.items():
        prompt = prompt.replace(k, v)

    try:
        res = client.generate_structured(
            prompt=prompt,
            response_schema=JobAnalysisSchema,
            max_output_tokens=settings.llm_max_output_tokens,
            temperature=settings.llm_temperature,
        )
        parsed = JobAnalysisSchema.model_validate(res.parsed)
        record = llm_dao.save_analysis(
            session,
            JobAnalysis(
                job_id=job.id,
                profile_hash=p_hash,
                prompt_version=ANALYZE_PROMPT_VERSION,
                result_json=parsed.model_dump_json(),
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
            ),
        )
        llm_dao.log_llm_call(
            session,
            call_type="analyze_job",
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cache_hit=False,
            latency_ms=res.latency_ms,
        )
        return AnalysisOutcome(analysis=parsed, record=record, cache_hit=False)
    except Exception as exc:
        llm_dao.log_llm_call(
            session,
            call_type="analyze_job",
            model=settings.gemini_model,
            cache_hit=False,
            error=str(exc)[:300],
        )
        return AnalysisOutcome(error_message=f"Não foi possível analisar a vaga com IA: {exc}")


def organize_cv_with_ai(
    session: Session,
    llm_client: Optional[LLMClient] = None,
) -> tuple[bool, str]:
    """Optionally clean/organize uploaded base CV Markdown once per file_hash."""
    settings = get_settings()
    cv = profile_dao.get_latest_cv_base(session)
    if cv is None:
        return False, "Envie um CV antes de organizar com IA."

    if cv.ai_organized_hash and cv.ai_organized_hash == cv.file_hash:
        llm_dao.log_llm_call(
            session,
            call_type="organize_cv",
            model=settings.gemini_model,
            cache_hit=True,
        )
        return True, "CV já organizado com IA (resultado em cache)."

    quota_err = usage_service.check_daily_quota(session)
    if quota_err:
        return False, quota_err

    if llm_client is None and not settings.gemini_api_key:
        return False, "GEMINI_API_KEY não configurada no .env."

    profile = profile_dao.get_or_create_profile(session)
    sanitized_cv = profile_service.sanitize_pii(cv.markdown_text, profile)[:8000]
    prompt_tpl = load_prompt(f"organize_cv_{ORGANIZE_PROMPT_VERSION}.md")
    prompt = prompt_tpl.replace("{cv_text}", sanitized_cv)

    client = llm_client or GeminiClient()
    try:
        res = client.generate_structured(
            prompt=prompt,
            response_schema=OrganizedCVSchema,
            max_output_tokens=1600,
            temperature=0.1,
        )
        parsed = OrganizedCVSchema.model_validate(res.parsed)
        cv.markdown_text = parsed.markdown.strip()
        new_hash = hashlib.sha256(cv.markdown_text.encode("utf-8")).hexdigest()
        cv.file_hash = new_hash
        cv.ai_organized_hash = new_hash
        profile_dao.save_cv_base(session, cv)

        llm_dao.log_llm_call(
            session,
            call_type="organize_cv",
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cache_hit=False,
            latency_ms=res.latency_ms,
        )
        return True, "CV organizado em Markdown com sucesso (sem dados pessoais enviados)."
    except Exception as exc:
        llm_dao.log_llm_call(
            session,
            call_type="organize_cv",
            model=settings.gemini_model,
            cache_hit=False,
            error=str(exc)[:300],
        )
        return False, f"Falha ao organizar CV com IA: {exc}"
