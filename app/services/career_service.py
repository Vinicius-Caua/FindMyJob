"""Career context: one-time structured brief generated from free text, cached by text hash."""

from dataclasses import dataclass
import hashlib
from typing import Optional

from sqlmodel import Session

from app.config import get_settings
from app.daos import llm_dao, profile_dao
from app.llm.client import LLMClient
from app.llm.gemini import GeminiClient
from app.llm.schemas import CareerBriefSchema
from app.models import Profile
from app.services import profile_service, usage_service
from app.services.analysis_service import load_prompt

CAREER_CONTEXT_MAX_CHARS = 15000
BRIEF_PROMPT_VERSION = "v1"
BRIEF_MAX_OUTPUT_TOKENS = 2000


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


def ensure_career_brief(session: Session, llm_client: Optional[LLMClient] = None) -> CareerBriefOutcome:
    """Return the cached brief for the current context hash, generating it once if needed."""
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
