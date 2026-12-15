"""SQLModel database models for FindMyJob."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    """Return timezone-naive UTC datetime for consistent SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Profile(SQLModel, table=True):
    """Single-user candidate profile."""

    __tablename__ = "profile"

    id: Optional[int] = Field(default=1, primary_key=True)
    name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    state: str = ""
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""
    seniority: str = "junior"
    seniority_min: str = ""
    seniority_max: str = ""
    about_me: str = ""
    tags_interest_json: str = "[]"
    tags_avoid_json: str = "[]"
    work_modes_json: str = '["remoto", "hibrido"]'
    accepted_locations_json: str = '["Brasil", "Remoto"]'
    languages: str = "Português (nativo)"
    salary_expectation: Optional[str] = None
    jobs_last_visit_at: Optional[datetime] = None
    jobs_previous_visit_at: Optional[datetime] = None
    career_context: str = ""
    career_brief_json: str = ""
    career_brief_hash: str = ""
    updated_at: datetime = Field(default_factory=utc_now)


class CVBase(SQLModel, table=True):
    """Uploaded base CV and its editable Markdown representation."""

    __tablename__ = "cv_base"

    id: Optional[int] = Field(default=None, primary_key=True)
    original_filename: str
    file_path: str
    mime_type: str = ""
    markdown_text: str = ""
    file_hash: str = Field(index=True)
    ai_organized_hash: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Job(SQLModel, table=True):
    """Normalized job listing aggregated from any source."""

    __tablename__ = "job"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_job_source_external"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source: str = Field(index=True)
    external_id: str = Field(index=True)
    url: str = Field(index=True)
    apply_url: str = ""
    title: str
    company: str = ""
    region: str = Field(default="brasil", index=True)
    state: str = Field(default="", index=True)
    city: str = ""
    location: str = ""
    work_mode: str = Field(default="nao_informado", index=True)
    seniority: str = Field(default="nao_informado", index=True)
    seniority_hint: str = ""
    description: str = ""
    salary: Optional[str] = None
    published_at: Optional[datetime] = Field(default=None, index=True)
    first_seen_at: datetime = Field(default_factory=utc_now, index=True)
    last_seen_at: datetime = Field(default_factory=utc_now, index=True)
    missed_runs: int = Field(default=0)
    status: str = Field(default="aberta", index=True)
    content_hash: str = Field(index=True)
    local_score: int = Field(default=0, index=True)
    matched_tags_json: str = "[]"
    is_manual: bool = Field(default=False)
    is_favorite: bool = Field(default=False, index=True)
    favorited_at: Optional[datetime] = None


class ProfileCVVersion(SQLModel, table=True):
    """Improved base CV version generated from profile tags and favorite jobs."""

    __tablename__ = "profile_cv_version"

    id: Optional[int] = Field(default=None, primary_key=True)
    cv_base_hash: str = Field(index=True)
    profile_hash: str = Field(index=True)
    favorites_hash: str = Field(index=True)
    markdown_text: str
    pdf_path: str = ""
    docx_path: str = ""
    changes_json: str = "[]"
    created_at: datetime = Field(default_factory=utc_now)


class JobAnalysis(SQLModel, table=True):
    """Cached AI fit analysis for a job and profile snapshot."""

    __tablename__ = "job_analysis"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    profile_hash: str = Field(index=True)
    prompt_version: str = Field(index=True)
    result_json: str
    input_tokens: int = 0
    output_tokens: int = 0
    created_at: datetime = Field(default_factory=utc_now)


class CareerOutput(SQLModel, table=True):
    """Cached career action output (recruiter message or interview prep) for a job."""

    __tablename__ = "career_output"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    kind: str = Field(index=True)
    brief_hash: str = Field(index=True)
    analysis_id: int = Field(index=True)
    prompt_version: str
    result_json: str
    input_tokens: int = 0
    output_tokens: int = 0
    created_at: datetime = Field(default_factory=utc_now)


class CVVersion(SQLModel, table=True):
    """Tailored CV version generated for a specific job."""

    __tablename__ = "cv_version"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    cv_base_hash: str = Field(index=True)
    analysis_hash: str = Field(index=True)
    markdown_text: str
    pdf_path: str = ""
    docx_path: str = ""
    changes_json: str = "[]"
    created_at: datetime = Field(default_factory=utc_now)


class Application(SQLModel, table=True):
    """User job application tracking record."""

    __tablename__ = "application"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", unique=True, index=True)
    cv_version_id: Optional[int] = Field(default=None, foreign_key="cv_version.id")
    status: str = Field(default="salva", index=True)
    applied_at: Optional[datetime] = None
    status_changed_at: datetime = Field(default_factory=utc_now, index=True)
    next_action_date: Optional[str] = None
    notes: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ApplicationEvent(SQLModel, table=True):
    """Immutable timeline entry for application status changes."""

    __tablename__ = "application_event"

    id: Optional[int] = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="application.id", index=True)
    previous_status: Optional[str] = None
    new_status: str
    note: str = ""
    created_at: datetime = Field(default_factory=utc_now, index=True)


class LLMCall(SQLModel, table=True):
    """Audit log of all LLM invocations and cache hits."""

    __tablename__ = "llm_call"

    id: Optional[int] = Field(default=None, primary_key=True)
    call_type: str = Field(index=True)
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hit: bool = Field(default=False, index=True)
    latency_ms: int = 0
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now, index=True)


class ScrapeRun(SQLModel, table=True):
    """Log row of one collection run (startup, scheduled or manual)."""

    __tablename__ = "scrape_run"

    id: Optional[int] = Field(default=None, primary_key=True)
    started_at: datetime = Field(default_factory=utc_now, index=True)
    finished_at: Optional[datetime] = Field(default=None, index=True)
    trigger: str = "manual"
    new_jobs: int = 0
    updated_jobs: int = 0
    closed_jobs: int = 0
    errors_json: str = "{}"
    source_details_json: str = "{}"


class CompanyBoard(SQLModel, table=True):
    """Company board on a recruiting system (ATS) read by the collection."""

    __tablename__ = "company_board"
    __table_args__ = (UniqueConstraint("ats", "slug", name="uq_company_board_ats_slug"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    ats: str = Field(index=True)
    slug: str
    enabled: bool = True
    origin: str = "padrao"
    last_status: str = ""
    last_error: str = ""
    last_total: int = 0
    last_kept: int = 0
    last_checked_at: Optional[datetime] = None
