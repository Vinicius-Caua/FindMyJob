"""Career context: one-time structured brief generated from free text, cached by text hash."""

from dataclasses import dataclass
import hashlib
import threading
from typing import Optional, Type

from pydantic import BaseModel

from sqlmodel import Session

from app.config import get_settings
from app.daos import job_dao, llm_dao, profile_dao
from app.llm.client import LLMClient
from app.llm.gemini import GeminiClient
from app.llm.schemas import CareerBriefSchema, InterviewPrepSchema, JobAnalysisSchema, RecruiterMessageSchema
from app.models import CareerOutput, Profile
from app.services import profile_service, usage_service
from app.services.analysis_service import load_prompt
from app.services.tailor_service import detect_job_language

CAREER_CONTEXT_MAX_CHARS = 15000
BRIEF_PROMPT_VERSION = "v1"
BRIEF_MAX_OUTPUT_TOKENS = 2000
ACTION_PROMPT_VERSION = "v1"
RECRUITER_MAX_OUTPUT_TOKENS = 800
INTERVIEW_MAX_OUTPUT_TOKENS = 3000


@dataclass
class CareerBriefOutcome:
    """Result wrapper for the career brief."""

    brief: Optional[CareerBriefSchema] = None
    cache_hit: bool = False
    limit_reached: bool = False
    needs_api_key: bool = False
    error_message: str = ""


def context_hash(text: str) -> str:
    """Hash (16 hex chars) of the career context without edge whitespace."""
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()[:16]


def has_career_context(profile: Profile) -> bool:
    """True when the profile has non-blank career context."""
    return bool((profile.career_context or "").strip())


_brief_lock = threading.Lock()


def ensure_career_brief(session: Session, llm_client: Optional[LLMClient] = None) -> CareerBriefOutcome:
    """Return the cached brief for the current context hash, generating it once if needed.

    Serialized so concurrent callers wait and then hit the cache instead of calling the LLM twice.
    """
    with _brief_lock:
        return _ensure_career_brief_locked(session, llm_client)


def _ensure_career_brief_locked(session: Session, llm_client: Optional[LLMClient]) -> CareerBriefOutcome:
    settings = get_settings()
    profile = profile_dao.get_or_create_profile(session)
    if not has_career_context(profile):
        return CareerBriefOutcome(error_message="Preencha o contexto de carreira no perfil primeiro.")

    c_hash = context_hash(profile.career_context)
    if profile.career_brief_json and profile.career_brief_hash == c_hash:
        try:
            brief = CareerBriefSchema.model_validate_json(profile.career_brief_json)
        except ValueError:
            brief = None
        if brief is not None:
            llm_dao.log_llm_call(
                session, call_type="career_brief", model=settings.gemini_model, cache_hit=True
            )
            return CareerBriefOutcome(brief=brief, cache_hit=True)

    quota_err = usage_service.check_daily_quota(session)
    if quota_err:
        return CareerBriefOutcome(limit_reached=True, error_message=quota_err)

    if llm_client is None and not settings.gemini_api_key:
        return CareerBriefOutcome(
            needs_api_key=True,
            error_message="Chave GEMINI_API_KEY não configurada no .env. Adicione sua chave gratuita do Google AI Studio para gerar o resumo de carreira.",
        )

    client = llm_client or GeminiClient()
    context = profile_service.sanitize_pii(profile.career_context.strip(), profile)
    prompt = load_prompt(f"career_brief_{BRIEF_PROMPT_VERSION}.md").replace("{career_context}", context)

    try:
        res = client.generate_structured(
            prompt=prompt,
            response_schema=CareerBriefSchema,
            max_output_tokens=BRIEF_MAX_OUTPUT_TOKENS,
            temperature=settings.llm_temperature,
        )
        parsed = CareerBriefSchema.model_validate(res.parsed)
        profile.career_brief_json = parsed.model_dump_json()
        profile.career_brief_hash = c_hash
        profile_dao.save_profile(session, profile)
        llm_dao.log_llm_call(
            session,
            call_type="career_brief",
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cache_hit=False,
            latency_ms=res.latency_ms,
        )
        return CareerBriefOutcome(brief=parsed)
    except Exception as exc:
        llm_dao.log_llm_call(
            session,
            call_type="career_brief",
            model=settings.gemini_model,
            cache_hit=False,
            error=str(exc)[:300],
        )
        return CareerBriefOutcome(error_message=f"Não foi possível gerar o resumo de carreira com IA: {exc}")


@dataclass
class CareerActionOutcome:
    """Result wrapper for recruiter message and interview prep."""

    result: Optional[BaseModel] = None
    cache_hit: bool = False
    limit_reached: bool = False
    needs_api_key: bool = False
    error_message: str = ""


def career_actions_available(session: Session, job_id: int) -> bool:
    """True when the profile has career context and the job already has an analysis."""
    profile = profile_dao.get_or_create_profile(session)
    return has_career_context(profile) and llm_dao.get_latest_analysis_for_job(session, job_id) is not None


def _run_career_action(
    session: Session,
    job_id: int,
    kind: str,
    schema: Type[BaseModel],
    max_output_tokens: int,
    llm_client: Optional[LLMClient],
) -> CareerActionOutcome:
    settings = get_settings()
    job = job_dao.get_job_by_id(session, job_id)
    if job is None:
        return CareerActionOutcome(error_message="Vaga não encontrada.")
    analysis_row = llm_dao.get_latest_analysis_for_job(session, job_id)
    if analysis_row is None:
        return CareerActionOutcome(error_message="Analise a vaga primeiro.")

    brief_out = ensure_career_brief(session, llm_client=llm_client)
    if brief_out.brief is None:
        return CareerActionOutcome(
            limit_reached=brief_out.limit_reached,
            needs_api_key=brief_out.needs_api_key,
            error_message=brief_out.error_message,
        )
    profile = profile_dao.get_or_create_profile(session)
    brief_hash = profile.career_brief_hash

    cached = llm_dao.get_cached_career_output(
        session, job_id, kind, brief_hash, analysis_row.id, ACTION_PROMPT_VERSION
    )
    if cached is not None:
        try:
            result = schema.model_validate_json(cached.result_json)
        except ValueError:
            result = None
        if result is not None:
            llm_dao.log_llm_call(session, call_type=kind, model=settings.gemini_model, cache_hit=True)
            return CareerActionOutcome(result=result, cache_hit=True)

    quota_err = usage_service.check_daily_quota(session)
    if quota_err:
        return CareerActionOutcome(limit_reached=True, error_message=quota_err)

    client = llm_client or GeminiClient()
    try:
        analysis = JobAnalysisSchema.model_validate_json(analysis_row.result_json)
        prompt = (
            load_prompt(f"{kind}_{ACTION_PROMPT_VERSION}.md")
            .replace("{job_language}", detect_job_language(job.title, analysis))
            .replace("{job_title}", job.title)
            .replace("{company}", job.company or "")
            .replace("{brief_json}", brief_out.brief.model_dump_json())
            .replace("{analysis_json}", analysis_row.result_json)
        )
        res = client.generate_structured(
            prompt=prompt,
            response_schema=schema,
            max_output_tokens=max_output_tokens,
            temperature=settings.llm_temperature,
        )
        parsed = schema.model_validate(res.parsed)
        llm_dao.save_career_output(
            session,
            CareerOutput(
                job_id=job_id,
                kind=kind,
                brief_hash=brief_hash,
                analysis_id=analysis_row.id,
                prompt_version=ACTION_PROMPT_VERSION,
                result_json=parsed.model_dump_json(),
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
            ),
        )
        llm_dao.log_llm_call(
            session,
            call_type=kind,
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cache_hit=False,
            latency_ms=res.latency_ms,
        )
        return CareerActionOutcome(result=parsed)
    except Exception as exc:
        llm_dao.log_llm_call(
            session, call_type=kind, model=settings.gemini_model, cache_hit=False, error=str(exc)[:300]
        )
        return CareerActionOutcome(error_message=f"Não foi possível gerar com IA: {exc}")


def generate_recruiter_message(
    session: Session, job_id: int, llm_client: Optional[LLMClient] = None
) -> CareerActionOutcome:
    """Short recruiter message built from the career brief and the job analysis."""
    return _run_career_action(
        session, job_id, "recruiter_message", RecruiterMessageSchema, RECRUITER_MAX_OUTPUT_TOKENS, llm_client
    )


def generate_interview_prep(
    session: Session, job_id: int, llm_client: Optional[LLMClient] = None
) -> CareerActionOutcome:
    """Interview preparation built from the career brief and the job analysis."""
    return _run_career_action(
        session, job_id, "interview_prep", InterviewPrepSchema, INTERVIEW_MAX_OUTPUT_TOKENS, llm_client
    )
