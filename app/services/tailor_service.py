"""CV tailoring service with caching, local header re-injection, and ATS-friendly PDF/DOCX export."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import List, Optional

from docx import Document
from docx.shared import Pt
import markdown as md_lib
from sqlmodel import Session
from weasyprint import HTML

from app.config import get_settings
from app.daos import job_dao, llm_dao, profile_dao
from app.llm.client import LLMClient
from app.llm.gemini import GeminiClient
from app.llm.schemas import JobAnalysisSchema, TailoredCVSchema
from app.models import CVVersion, ProfileCVVersion
from app.services import analysis_service, profile_service, scoring_service, usage_service

TAILOR_PROMPT_VERSION = "v1"
IMPROVE_PROMPT_VERSION = "v1"


@dataclass
class ProfileImproveOutcome:
    """Result returned by improve_base_cv_for_profile."""

    version: Optional[ProfileCVVersion] = None
    changes: List[str] = None  # type: ignore[assignment]
    cache_hit: bool = False
    error_message: str = ""

    def __post_init__(self):
        if self.changes is None:
            self.changes = []


@dataclass
class TailorOutcome:
    """Result returned by tailor_cv_for_job."""

    version: Optional[CVVersion] = None
    changes: List[str] = None  # type: ignore[assignment]
    cache_hit: bool = False
    error_message: str = ""

    def __post_init__(self):
        if self.changes is None:
            self.changes = []


def _detect_job_language(title: str, analysis: JobAnalysisSchema) -> str:
    sample = f"{title} {' '.join(analysis.resumo)}".lower()
    en_markers = ["engineer", "developer", "backend", "frontend", "software", "intern", "data"]
    pt_markers = ["desenvolvedor", "estágio", "estagio", "analista", "vaga", "dados", "engenheiro", "pessoa"]
    en_score = sum(1 for w in en_markers if w in sample)
    pt_score = sum(1 for w in pt_markers if w in sample)
    return "English" if en_score > pt_score and not any(c in sample for c in "ãõçáéíóú") else "Portuguese (pt-BR)"


def render_ats_pdf(full_markdown: str, output_path: Path) -> Path:
    """Render single-column, table-free, image-free ATS-friendly PDF using WeasyPrint."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    body_html = md_lib.markdown(full_markdown, extensions=["extra"])
    html_doc = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<style>
  @page {{
    size: A4;
    margin: 15mm 16mm;
  }}
  body {{
    font-family: "DejaVu Sans", Arial, sans-serif;
    font-size: 10pt;
    line-height: 1.42;
    color: #111827;
  }}
  h1 {{
    font-size: 16pt;
    margin: 0 0 4pt 0;
    color: #0f172a;
  }}
  h2 {{
    font-size: 11.5pt;
    margin: 11pt 0 4pt 0;
    padding-bottom: 2pt;
    border-bottom: 1px solid #cbd5e1;
    color: #0f172a;
    text-transform: uppercase;
  }}
  h3 {{
    font-size: 10.5pt;
    margin: 7pt 0 2pt 0;
    color: #1e293b;
  }}
  p {{
    margin: 0 0 5pt 0;
  }}
  ul {{
    margin: 2pt 0 6pt 0;
    padding-left: 16pt;
  }}
  li {{
    margin-bottom: 2.5pt;
  }}
</style>
</head>
<body>
{body_html}
</body>
</html>"""
    HTML(string=html_doc).write_pdf(str(output_path))
    return output_path


def _add_formatted_runs(paragraph, text: str) -> None:
    """Support simple **bold** inline markdown in DOCX without raw asterisks."""
    parts = re.split(r"(\*\*[^*]+\*\*)", text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        else:
            paragraph.add_run(part)


def render_ats_docx(full_markdown: str, output_path: Path) -> Path:
    """Render single-column, table-free, image-free ATS-friendly DOCX using python-docx."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    for raw_line in full_markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("# "):
            h = doc.add_heading(line[2:].strip(), level=1)
            h.paragraph_format.space_after = Pt(3)
        elif line.startswith("## "):
            h = doc.add_heading(line[3:].strip(), level=2)
            h.paragraph_format.space_before = Pt(8)
            h.paragraph_format.space_after = Pt(2)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=3)
        elif line.startswith(("- ", "* ")):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_after = Pt(2)
            _add_formatted_runs(p, line[2:].strip())
        else:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(3)
            _add_formatted_runs(p, line)

    doc.save(str(output_path))
    return output_path


def tailor_cv_for_job(
    session: Session,
    job_id: int,
    llm_client: Optional[LLMClient] = None,
) -> TailorOutcome:
    """Generate a tailored CV version using cached analysis JSON (not raw job description)."""
    settings = get_settings()
    job = job_dao.get_job_by_id(session, job_id)
    if job is None:
        return TailorOutcome(error_message="Vaga não encontrada.")

    cv = profile_dao.get_latest_cv_base(session)
    if cv is None or not cv.markdown_text.strip():
        return TailorOutcome(error_message="Envie seu CV base na aba 'Perfil & CV' antes de adaptar para esta vaga.")

    analysis_outcome = analysis_service.analyze_job(session, job_id, llm_client=llm_client)
    if analysis_outcome.analysis is None:
        return TailorOutcome(error_message=analysis_outcome.error_message or "Não foi possível analisar a vaga antes de adaptar o CV.")

    analysis = analysis_outcome.analysis
    analysis_json_str = analysis.model_dump_json()
    analysis_hash = hashlib.sha256(analysis_json_str.encode("utf-8")).hexdigest()[:16]

    cached = llm_dao.get_cached_cv_version(session, job_id, cv.file_hash, analysis_hash)
    if cached is not None:
        llm_dao.log_llm_call(
            session,
            call_type="tailor_cv",
            model=settings.gemini_model,
            cache_hit=True,
        )
        return TailorOutcome(
            version=cached,
            changes=profile_service.parse_json_list(cached.changes_json),
            cache_hit=True,
        )

    quota_err = usage_service.check_daily_quota(session)
    if quota_err:
        return TailorOutcome(error_message=quota_err)

    if llm_client is None and not settings.gemini_api_key:
        return TailorOutcome(error_message="Chave GEMINI_API_KEY não configurada no .env.")

    profile = profile_dao.get_or_create_profile(session)
    compact_profile = profile_service.build_compact_profile(profile)
    sanitized_cv = profile_service.sanitize_pii(cv.markdown_text, profile)[:8000]
    job_lang = _detect_job_language(job.title, analysis)

    prompt_tpl = analysis_service.load_prompt(f"tailor_cv_{TAILOR_PROMPT_VERSION}.md")
    replacements = {
        "{job_language}": job_lang,
        "{job_title}": job.title,
        "{compact_profile}": compact_profile,
        "{analysis_json}": analysis_json_str,
        "{base_cv_markdown}": sanitized_cv,
    }
    prompt = prompt_tpl
    for k, v in replacements.items():
        prompt = prompt.replace(k, v)

    client = llm_client or GeminiClient()
    try:
        res = client.generate_structured(
            prompt=prompt,
            response_schema=TailoredCVSchema,
            max_output_tokens=2200,
            temperature=settings.llm_temperature,
        )
        parsed = TailoredCVSchema.model_validate(res.parsed)

        # Re-insert candidate contact header locally (never from LLM)
        contact_header = profile_service.build_contact_header(profile)
        body_md = parsed.cv_markdown.strip()
        full_md = f"{contact_header}\n\n{body_md}".strip()

        base_name = f"cv_job{job.id}_{cv.file_hash[:8]}_{analysis_hash[:8]}"
        pdf_path = render_ats_pdf(full_md, settings.generated_cvs_path / f"{base_name}.pdf")
        docx_path = render_ats_docx(full_md, settings.generated_cvs_path / f"{base_name}.docx")

        version = llm_dao.save_cv_version(
            session,
            CVVersion(
                job_id=job.id,
                cv_base_hash=cv.file_hash,
                analysis_hash=analysis_hash,
                markdown_text=full_md,
                pdf_path=str(pdf_path),
                docx_path=str(docx_path),
                changes_json=json.dumps(parsed.mudancas, ensure_ascii=False),
            ),
        )
        llm_dao.log_llm_call(
            session,
            call_type="tailor_cv",
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cache_hit=False,
            latency_ms=res.latency_ms,
        )
        return TailorOutcome(version=version, changes=parsed.mudancas, cache_hit=False)
    except Exception as exc:
        llm_dao.log_llm_call(
            session,
            call_type="tailor_cv",
            model=settings.gemini_model,
            cache_hit=False,
            error=str(exc)[:300],
        )
        return TailorOutcome(error_message=f"Erro ao adaptar CV: {exc}")


def improve_base_cv_for_profile(
    session: Session,
    llm_client: Optional[LLMClient] = None,
) -> ProfileImproveOutcome:
    """Improve base CV overall using profile tags and favorited jobs (cached, zero PII)."""
    settings = get_settings()
    cv = profile_dao.get_latest_cv_base(session)
    if cv is None or not cv.markdown_text.strip():
        return ProfileImproveOutcome(error_message="Envie seu CV base antes de gerar a versão melhorada.")

    profile = profile_dao.get_or_create_profile(session)
    profile_hash = profile_service.compute_profile_hash(profile)
    taste = scoring_service.get_current_taste_profile(session)

    cached = llm_dao.get_cached_profile_cv_version(
        session,
        cv_base_hash=cv.file_hash,
        profile_hash=profile_hash,
        favorites_hash=taste.favorites_hash,
    )
    if cached is not None:
        llm_dao.log_llm_call(
            session,
            call_type="improve_base_cv",
            model=settings.gemini_model,
            cache_hit=True,
        )
        return ProfileImproveOutcome(
            version=cached,
            changes=profile_service.parse_json_list(cached.changes_json),
            cache_hit=True,
        )

    quota_err = usage_service.check_daily_quota(session)
    if quota_err:
        return ProfileImproveOutcome(error_message=quota_err)

    if llm_client is None and not settings.gemini_api_key:
        return ProfileImproveOutcome(error_message="Chave GEMINI_API_KEY não configurada no .env.")

    compact_profile = profile_service.build_compact_profile(profile)
    sanitized_cv = profile_service.sanitize_pii(cv.markdown_text, profile)[:8000]
    if taste.favorite_count > 0:
        fav_summary = (
            f"Liked jobs count: {taste.favorite_count}\n"
            f"Recurring keywords in liked jobs: {', '.join(taste.keywords) or 'none'}\n"
            f"Preferred work mode: {taste.preferred_work_mode or 'any'}\n"
            f"Sample liked titles: {'; '.join(taste.sample_titles)}"
        )
    else:
        fav_summary = "No favorited jobs yet; focus on the candidate's target interest tags and seniority."

    prompt_tpl = analysis_service.load_prompt(f"improve_base_cv_{IMPROVE_PROMPT_VERSION}.md")
    replacements = {
        "{compact_profile}": compact_profile,
        "{favorites_summary}": fav_summary,
        "{base_cv_markdown}": sanitized_cv,
    }
    prompt = prompt_tpl
    for k, v in replacements.items():
        prompt = prompt.replace(k, v)

    client = llm_client or GeminiClient()
    try:
        res = client.generate_structured(
            prompt=prompt,
            response_schema=TailoredCVSchema,
            max_output_tokens=2200,
            temperature=settings.llm_temperature,
        )
        parsed = TailoredCVSchema.model_validate(res.parsed)

        contact_header = profile_service.build_contact_header(profile)
        full_md = f"{contact_header}\n\n{parsed.cv_markdown.strip()}".strip()

        base_name = f"cv_profile_{cv.file_hash[:8]}_{profile_hash[:8]}_{taste.favorites_hash[:6]}"
        pdf_path = render_ats_pdf(full_md, settings.generated_cvs_path / f"{base_name}.pdf")
        docx_path = render_ats_docx(full_md, settings.generated_cvs_path / f"{base_name}.docx")

        version = llm_dao.save_profile_cv_version(
            session,
            ProfileCVVersion(
                cv_base_hash=cv.file_hash,
                profile_hash=profile_hash,
                favorites_hash=taste.favorites_hash,
                markdown_text=full_md,
                pdf_path=str(pdf_path),
                docx_path=str(docx_path),
                changes_json=json.dumps(parsed.mudancas, ensure_ascii=False),
            ),
        )
        llm_dao.log_llm_call(
            session,
            call_type="improve_base_cv",
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cache_hit=False,
            latency_ms=res.latency_ms,
        )
        return ProfileImproveOutcome(version=version, changes=parsed.mudancas, cache_hit=False)
    except Exception as exc:
        llm_dao.log_llm_call(
            session,
            call_type="improve_base_cv",
            model=settings.gemini_model,
            cache_hit=False,
            error=str(exc)[:300],
        )
        return ProfileImproveOutcome(error_message=f"Erro ao melhorar CV base: {exc}")
