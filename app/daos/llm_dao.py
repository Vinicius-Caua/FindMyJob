"""DAO for JobAnalysis cache, CVVersion cache, and LLMCall usage metrics."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlmodel import Session, select

from app.models import CareerOutput, CVVersion, JobAnalysis, LLMCall, ProfileCVVersion, utc_now


def get_cached_analysis(
    session: Session,
    job_id: int,
    profile_hash: str,
    prompt_version: str,
) -> Optional[JobAnalysis]:
    """Retrieve cached AI analysis matching (job_id, profile_hash, prompt_version)."""
    stmt = select(JobAnalysis).where(
        JobAnalysis.job_id == job_id,
        JobAnalysis.profile_hash == profile_hash,
        JobAnalysis.prompt_version == prompt_version,
    )
    return session.exec(stmt).first()


def get_latest_analysis_for_job(session: Session, job_id: int) -> Optional[JobAnalysis]:
    """Return latest stored JobAnalysis for a job."""
    stmt = select(JobAnalysis).where(JobAnalysis.job_id == job_id).order_by(JobAnalysis.id.desc()).limit(1)
    return session.exec(stmt).first()


def save_analysis(session: Session, analysis: JobAnalysis) -> JobAnalysis:
    """Persist JobAnalysis record."""
    session.add(analysis)
    session.commit()
    session.refresh(analysis)
    return analysis


def get_cached_cv_version(
    session: Session,
    job_id: int,
    cv_base_hash: str,
    analysis_hash: str,
) -> Optional[CVVersion]:
    """Retrieve cached tailored CV matching (job_id, cv_base_hash, analysis_hash)."""
    stmt = select(CVVersion).where(
        CVVersion.job_id == job_id,
        CVVersion.cv_base_hash == cv_base_hash,
        CVVersion.analysis_hash == analysis_hash,
    )
    return session.exec(stmt).first()


def get_cv_version_by_id(session: Session, version_id: int) -> Optional[CVVersion]:
    """Retrieve CVVersion by ID."""
    return session.get(CVVersion, version_id)


def list_cv_versions_for_job(session: Session, job_id: int) -> List[CVVersion]:
    """List tailored CV versions for a job newest-first."""
    stmt = select(CVVersion).where(CVVersion.job_id == job_id).order_by(CVVersion.id.desc())
    return list(session.exec(stmt).all())


def save_cv_version(session: Session, version: CVVersion) -> CVVersion:
    """Persist CVVersion record."""
    session.add(version)
    session.commit()
    session.refresh(version)
    return version


def get_cached_profile_cv_version(
    session: Session,
    cv_base_hash: str,
    profile_hash: str,
    favorites_hash: str,
) -> Optional[ProfileCVVersion]:
    """Retrieve cached improved base CV matching (cv_base_hash, profile_hash, favorites_hash)."""
    stmt = select(ProfileCVVersion).where(
        ProfileCVVersion.cv_base_hash == cv_base_hash,
        ProfileCVVersion.profile_hash == profile_hash,
        ProfileCVVersion.favorites_hash == favorites_hash,
    )
    return session.exec(stmt).first()


def get_profile_cv_version_by_id(session: Session, version_id: int) -> Optional[ProfileCVVersion]:
    """Retrieve ProfileCVVersion by ID."""
    return session.get(ProfileCVVersion, version_id)


def list_profile_cv_versions(session: Session) -> List[ProfileCVVersion]:
    """List improved base CV versions newest-first."""
    stmt = select(ProfileCVVersion).order_by(ProfileCVVersion.id.desc())
    return list(session.exec(stmt).all())


def save_profile_cv_version(session: Session, version: ProfileCVVersion) -> ProfileCVVersion:
    """Persist ProfileCVVersion record."""
    session.add(version)
    session.commit()
    session.refresh(version)
    return version


def log_llm_call(
    session: Session,
    call_type: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_hit: bool = False,
    latency_ms: int = 0,
    error: Optional[str] = None,
) -> LLMCall:
    """Record every LLM invocation or cache hit in llm_call table."""
    entry = LLMCall(
        call_type=call_type,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_hit=cache_hit,
        latency_ms=latency_ms,
        error=error,
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def get_today_usage_totals(
    session: Session,
    day_start_utc: Optional[datetime] = None,
) -> Dict[str, int]:
    """Return real calls, tokens, and cache hits since day_start_utc (naive UTC)."""
    ref_start = day_start_utc or utc_now().replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = select(LLMCall).where(LLMCall.created_at >= ref_start)
    calls = list(session.exec(stmt).all())
    real_ok = [c for c in calls if not c.cache_hit and c.error is None]
    in_tok = sum(c.input_tokens for c in real_ok)
    out_tok = sum(c.output_tokens for c in real_ok)
    return {
        "real_calls": len(real_ok),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": in_tok + out_tok,
        "cache_hits": len([c for c in calls if c.cache_hit]),
    }


def count_today_real_calls(
    session: Session,
    now: Optional[datetime] = None,
    day_start_utc: Optional[datetime] = None,
) -> int:
    """Count non-cached successful LLM API calls made on the current day."""
    ref = now or utc_now()
    day_start = day_start_utc or ref.replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = select(LLMCall).where(
        LLMCall.created_at >= day_start,
        LLMCall.cache_hit == False,  # noqa: E712
        LLMCall.error.is_(None),
    )
    return len(session.exec(stmt).all())


def get_usage_metrics(
    session: Session,
    now: Optional[datetime] = None,
    day_start_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Compute daily and monthly call counts, token totals, cache hit rate, and recent history."""
    ref = now or utc_now()
    day_start = day_start_utc or ref.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = ref.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    all_calls = list(session.exec(select(LLMCall).order_by(LLMCall.id.desc())).all())
    today_calls = [c for c in all_calls if c.created_at >= day_start]
    month_calls = [c for c in all_calls if c.created_at >= month_start]

    today_real = [c for c in today_calls if not c.cache_hit and c.error is None]
    month_real = [c for c in month_calls if not c.cache_hit and c.error is None]

    total_non_error = [c for c in month_calls if c.error is None]
    cache_hits_month = [c for c in total_non_error if c.cache_hit]
    hit_rate = round((len(cache_hits_month) / len(total_non_error)) * 100, 1) if total_non_error else 0.0

    return {
        "today_real_calls": len(today_real),
        "today_cache_hits": len([c for c in today_calls if c.cache_hit]),
        "today_input_tokens": sum(c.input_tokens for c in today_real),
        "today_output_tokens": sum(c.output_tokens for c in today_real),
        "month_real_calls": len(month_real),
        "month_cache_hits": len(cache_hits_month),
        "month_input_tokens": sum(c.input_tokens for c in month_real),
        "month_output_tokens": sum(c.output_tokens for c in month_real),
        "cache_hit_rate": hit_rate,
        "recent_calls": all_calls[:25],
    }


def get_cached_career_output(
    session: Session, job_id: int, kind: str, brief_hash: str, analysis_id: int, prompt_version: str
) -> Optional[CareerOutput]:
    """Return cached career action output for the exact (job, kind, brief, analysis, prompt) key."""
    stmt = select(CareerOutput).where(
        CareerOutput.job_id == job_id,
        CareerOutput.kind == kind,
        CareerOutput.brief_hash == brief_hash,
        CareerOutput.analysis_id == analysis_id,
        CareerOutput.prompt_version == prompt_version,
    )
    return session.exec(stmt).first()


def save_career_output(session: Session, output: CareerOutput) -> CareerOutput:
    """Persist CareerOutput record."""
    session.add(output)
    session.commit()
    session.refresh(output)
    return output
