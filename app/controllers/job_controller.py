"""Controller for job listing, filtering, manual collection refresh, and job detail."""

import logging
import math
from pathlib import Path
from typing import Dict, List
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from app.config import REGION_OPTIONS, SENIORITY_OPTIONS, WORK_MODE_OPTIONS
from app.daos import job_dao, profile_dao
from app.db import get_session
from app.models import Job
from app.scrapers import get_registered_sources
from app.services import career_service, profile_service, scoring_service, scraper_service
from app.services.profile_service import parse_json_list

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _build_linkedin_search_url(session: Session) -> str:
    profile = profile_dao.get_or_create_profile(session)
    tags = parse_json_list(profile.tags_interest_json)[:3]
    sen_label = {
        "estagio": "estagio",
        "junior": "junior",
        "pleno": "pleno",
        "senior": "senior",
        "transicao_de_carreira": "junior",
    }.get(profile_service.get_seniority_range(profile)[0], "")
    kw = " ".join(tags + ([sen_label] if sen_label else [])) or "desenvolvedor"
    loc = profile.city or "Brazil"
    return f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(kw)}&location={quote_plus(loc)}"


def _serialize_job_card(job: Job) -> Dict:
    return {
        "job": job,
        "matched_tags": parse_json_list(job.matched_tags_json),
    }


def _query_context(request: Request, session: Session) -> Dict:
    params = request.query_params
    q = params.get("q", "").strip()
    source = params.get("source", "").strip()
    region = params.get("region", "").strip()
    state = params.get("state", "").strip()
    work_mode = params.get("work_mode", "").strip()
    seniority = params.get("seniority", "").strip()
    tag = params.get("tag", "").strip()
    days_raw = params.get("days", "0")
    days = int(days_raw) if days_raw.isdigit() else 0
    only_new = params.get("only_new", "") in ("1", "true", "on")
    only_favorites = params.get("only_favorites", "") in ("1", "true", "on")
    include_closed = params.get("include_closed", "") in ("1", "true", "on")
    sort = params.get("sort", "score")
    page_raw = params.get("page", "1")
    page = max(1, int(page_raw)) if page_raw.isdigit() else 1
    per_page = 15

    profile = profile_dao.get_or_create_profile(session)
    previous_visit = profile.jobs_previous_visit_at

    jobs, total = job_dao.search_jobs(
        session,
        q=q,
        source=source,
        region=region,
        state=state,
        work_mode=work_mode,
        seniority=seniority,
        tag=tag,
        days=days,
        only_new=only_new,
        new_since=previous_visit,
        only_favorites=only_favorites,
        include_closed=include_closed,
        sort=sort,
        page=page,
        per_page=per_page,
    )
    facets = job_dao.get_filter_facets(session)
    taste = scoring_service.get_current_taste_profile(session)
    total_pages = max(1, math.ceil(total / per_page))

    return {
        "items": [_serialize_job_card(j) for j in jobs],
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "facets": facets,
        "taste": taste,
        "filters": {
            "q": q,
            "source": source,
            "region": region,
            "state": state,
            "work_mode": work_mode,
            "seniority": seniority,
            "tag": tag,
            "days": days,
            "only_new": only_new,
            "only_favorites": only_favorites,
            "include_closed": include_closed,
            "sort": sort,
        },
        "previous_visit_at": previous_visit,
        "new_count": job_dao.count_new_jobs(session, previous_visit) if previous_visit else 0,
        "region_options": REGION_OPTIONS,
        "work_mode_options": WORK_MODE_OPTIONS,
        "seniority_options": SENIORITY_OPTIONS,
    }


@router.get("", response_class=HTMLResponse)
def list_jobs(request: Request, session: Session = Depends(get_session)):
    is_htmx = request.headers.get("HX-Request") == "true"
    if not is_htmx:
        try:
            profile_service.register_jobs_visit(session)
        except Exception:
            session.rollback()
            logger.warning("Could not register jobs visit", exc_info=True)
    ctx = _query_context(request, session)
    all_plugins = get_registered_sources()
    ctx.update(
        {
            "active_nav": "jobs",
            "linkedin_url": _build_linkedin_search_url(session),
            "active_plugins": [s for s in all_plugins if s.is_configured()],
            "unconfigured_plugins": [s for s in all_plugins if not s.is_configured()],
            "scrape_report": None,
        }
    )
    if is_htmx:
        return templates.TemplateResponse(request=request, name="partials/jobs_list.html", context=ctx)
    return templates.TemplateResponse(request=request, name="jobs.html", context=ctx)


@router.post("/refresh", response_class=HTMLResponse)
def refresh_jobs(request: Request, session: Session = Depends(get_session)):
    report = scraper_service.run_collection_tracked(session, "manual")
    ctx = _query_context(request, session)
    ctx["scrape_report"] = report
    ctx["collection_busy"] = report is None
    if request.headers.get("HX-Request") == "true":
        return templates.TemplateResponse(request=request, name="partials/jobs_list.html", context=ctx)
    return RedirectResponse(url="/jobs", status_code=303)


@router.post("/manual", response_class=HTMLResponse)
def add_manual_job(
    title: str = Form(...),
    company: str = Form(""),
    url: str = Form(""),
    location: str = Form(""),
    region: str = Form("brasil"),
    work_mode: str = Form(""),
    seniority: str = Form(""),
    salary: str = Form(""),
    description: str = Form(...),
    session: Session = Depends(get_session),
):
    job = scraper_service.create_manual_job(
        session=session,
        title=title,
        company=company,
        url=url,
        description=description,
        location=location,
        work_mode=work_mode,
        seniority=seniority,
        region=region,
        salary=salary,
    )
    return RedirectResponse(url=f"/jobs/{job.id}", status_code=303)


@router.get("/{job_id}", response_class=HTMLResponse)
def job_detail(request: Request, job_id: int, session: Session = Depends(get_session)):
    job = job_dao.get_job_by_id(session, job_id)
    if job is None:
        return HTMLResponse("Vaga não encontrada.", status_code=404)

    matched_tags = parse_json_list(job.matched_tags_json)

    # Load cached analysis, CV versions, and application state if Phase 3-5 modules are present
    cached_analysis = None
    cached_outcome = None
    cv_versions = []
    application = None
    try:
        from app.services import analysis_service
        cached_analysis = analysis_service.get_cached_analysis_for_job(session, job.id)
        if cached_analysis is not None:
            cached_outcome = analysis_service.AnalysisOutcome(analysis=cached_analysis, cache_hit=True)
    except ImportError:
        pass
    try:
        from app.daos import llm_dao
        cv_versions = llm_dao.list_cv_versions_for_job(session, job.id)
    except ImportError:
        pass
    try:
        from app.daos import application_dao
        application = application_dao.get_application_by_job_id(session, job.id)
    except ImportError:
        pass

    profile_data = profile_service.get_profile_view_data(session)
    company_channels = scraper_service.extract_company_channels(job)

    return templates.TemplateResponse(
        request=request,
        name="job_detail.html",
        context={
            "active_nav": "jobs",
            "job": job,
            "matched_tags": matched_tags,
            "cached_analysis": cached_analysis,
            "cached_outcome": cached_outcome,
            "company_channels": company_channels,
            "cv_versions": cv_versions,
            "application": application,
            "has_cv_base": profile_data["cv"] is not None,
            "job_id": job.id,
            "career_actions_available": career_service.career_actions_available(session, job.id),
        },
    )


@router.post("/{job_id}/favorite", response_class=HTMLResponse)
def toggle_job_favorite(request: Request, job_id: int, session: Session = Depends(get_session)):
    job = job_dao.toggle_favorite(session, job_id)
    if job is None:
        return HTMLResponse("Vaga não encontrada.", status_code=404)
    scoring_service.rescore_all_jobs(session)
    if request.headers.get("HX-Request") == "true":
        return templates.TemplateResponse(
            request=request,
            name="partials/favorite_button.html",
            context={"j": job},
        )
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


@router.get("/{job_id}/analysis", response_class=HTMLResponse)
def get_job_analysis(request: Request, job_id: int, session: Session = Depends(get_session)):
    from app.services import analysis_service

    outcome = analysis_service.analyze_job(session, job_id)
    return templates.TemplateResponse(
        request=request,
        name="partials/job_analysis.html",
        context={
            "job_id": job_id,
            "outcome": outcome,
            "career_actions_available": career_service.career_actions_available(session, job_id),
        },
        headers={"HX-Trigger": "quota-updated"},
    )


@router.post("/{job_id}/recruiter-message", response_class=HTMLResponse)
def post_recruiter_message(request: Request, job_id: int, session: Session = Depends(get_session)):
    outcome = career_service.generate_recruiter_message(session, job_id)
    return templates.TemplateResponse(
        request=request,
        name="partials/career_recruiter_message.html",
        context={"outcome": outcome},
        headers={"HX-Trigger": "quota-updated"},
    )


@router.post("/{job_id}/interview-prep", response_class=HTMLResponse)
def post_interview_prep(request: Request, job_id: int, session: Session = Depends(get_session)):
    outcome = career_service.generate_interview_prep(session, job_id)
    return templates.TemplateResponse(
        request=request,
        name="partials/career_interview_prep.html",
        context={"outcome": outcome},
        headers={"HX-Trigger": "quota-updated"},
    )
