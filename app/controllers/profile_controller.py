"""Controller for candidate profile and base CV upload/editing/improvement."""

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from app.config import (
    LANGUAGE_LEVELS,
    LANGUAGE_SUGGESTIONS,
    REGION_OPTIONS,
    SENIORITY_OPTIONS,
    TAG_SUGGESTIONS,
    WORK_MODE_OPTIONS,
)
from app.db import get_session
from app.services import profile_service

router = APIRouter(prefix="/profile", tags=["profile"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _render_profile(
    request: Request,
    session: Session,
    message: str = "",
    error: str = "",
    cv_message: str = "",
    cv_error: str = "",
    improved_outcome=None,
    status_code: int = 200,
) -> HTMLResponse:
    data = profile_service.get_profile_view_data(session)
    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={
            "active_nav": "profile",
            "seniority_options": SENIORITY_OPTIONS,
            "work_mode_options": WORK_MODE_OPTIONS,
            "region_options": REGION_OPTIONS,
            "tag_suggestions": TAG_SUGGESTIONS,
            "language_suggestions": LANGUAGE_SUGGESTIONS,
            "language_levels": LANGUAGE_LEVELS,
            "message": message,
            "error": error,
            "cv_message": cv_message,
            "cv_error": cv_error,
            "improved_outcome": improved_outcome,
            **data,
        },
        status_code=status_code,
    )


def _render_cv_panel_or_full(
    request: Request,
    session: Session,
    cv_message: str = "",
    cv_error: str = "",
    improved_outcome=None,
    status_code: int = 200,
    headers: dict | None = None,
) -> HTMLResponse:
    if request.headers.get("HX-Request") == "true":
        data = profile_service.get_profile_view_data(session)
        return templates.TemplateResponse(
            request=request,
            name="partials/profile_cv_panel.html",
            context={
                "cv_message": cv_message,
                "cv_error": cv_error,
                "improved_outcome": improved_outcome,
                **data,
            },
            status_code=status_code,
            headers=headers or {},
        )
    resp = _render_profile(
        request,
        session,
        message=cv_message,
        error=cv_error,
        cv_message=cv_message,
        cv_error=cv_error,
        improved_outcome=improved_outcome,
        status_code=status_code,
    )
    if headers:
        for k, v in headers.items():
            resp.headers[k] = v
    return resp


@router.get("", response_class=HTMLResponse)
def view_profile(request: Request, session: Session = Depends(get_session), saved: str = ""):
    msg = "Perfil salvo com sucesso." if saved == "1" else ""
    return _render_profile(request, session, message=msg)


@router.post("", response_class=HTMLResponse)
async def update_profile(request: Request, session: Session = Depends(get_session)):
    form = await request.form()
    payload = {
        "name": form.get("name", ""),
        "email": form.get("email", ""),
        "phone": form.get("phone", ""),
        "city": form.get("city", ""),
        "state": form.get("state", ""),
        "linkedin": form.get("linkedin", ""),
        "github": form.get("github", ""),
        "portfolio": form.get("portfolio", ""),
        "seniority": form.get("seniority", "junior"),
        "seniority_min": form.get("seniority_min", ""),
        "seniority_max": form.get("seniority_max", ""),
        "about_me": form.get("about_me", ""),
        "tags_interest": form.get("tags_interest", ""),
        "tags_avoid": form.get("tags_avoid", ""),
        "work_modes": form.getlist("work_modes"),
        "accepted_locations": form.get("accepted_locations", ""),
        "languages": form.get("languages", ""),
        "salary_expectation": form.get("salary_expectation", ""),
    }
    if "career_context" in form:
        payload["career_context"] = form.get("career_context", "")
    profile_service.update_profile_from_form(session, payload)
    try:
        from app.services import scoring_service
        scoring_service.rescore_all_jobs(session)
    except ImportError:
        pass
    return RedirectResponse(url="/profile?saved=1", status_code=303)


@router.post("/cv/upload", response_class=HTMLResponse)
async def upload_cv(
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    content = await file.read()
    try:
        profile_service.save_uploaded_cv(
            session=session,
            filename=file.filename or "cv.pdf",
            content=content,
            mime_type=file.content_type or "",
        )
        return _render_cv_panel_or_full(
            request,
            session,
            cv_message="CV enviado e texto extraído localmente com sucesso (seus dados digitados ao lado foram preservados).",
        )
    except ValueError as exc:
        return _render_cv_panel_or_full(request, session, cv_error=str(exc), status_code=400)


@router.post("/cv/markdown", response_class=HTMLResponse)
def save_cv_markdown(
    request: Request,
    markdown_text: str = Form(...),
    session: Session = Depends(get_session),
):
    cv = profile_service.update_cv_markdown(session, markdown_text)
    if cv is None:
        return _render_cv_panel_or_full(request, session, cv_error="Envie um arquivo de CV antes de editar.", status_code=400)
    return _render_cv_panel_or_full(request, session, cv_message="Texto em Markdown do CV atualizado.")


@router.post("/cv/organize-ai", response_class=HTMLResponse)
def organize_cv_ai(request: Request, session: Session = Depends(get_session)):
    from app.services import analysis_service

    ok, msg = analysis_service.organize_cv_with_ai(session)
    hdrs = {"HX-Trigger": "quota-updated"}
    if ok:
        return _render_cv_panel_or_full(request, session, cv_message=msg, headers=hdrs)
    return _render_cv_panel_or_full(
        request,
        session,
        cv_error=msg,
        status_code=400 if "Envie" in msg else 200,
        headers=hdrs,
    )


@router.post("/cv/improve", response_class=HTMLResponse)
def improve_cv_from_profile(request: Request, session: Session = Depends(get_session)):
    from app.services import tailor_service

    outcome = tailor_service.improve_base_cv_for_profile(session)
    hdrs = {"HX-Trigger": "quota-updated"}
    if outcome.error_message:
        return _render_cv_panel_or_full(request, session, cv_error=outcome.error_message, headers=hdrs)
    msg = "CV melhorado com base nas suas tags e vagas favoritas!"
    if outcome.cache_hit:
        msg = "CV melhorado recuperado do cache (0 tokens gastos)."
    return _render_cv_panel_or_full(
        request,
        session,
        cv_message=msg,
        improved_outcome=outcome,
        headers=hdrs,
    )
