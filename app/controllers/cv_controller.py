"""Controller for tailored CV generation, preview, version history, and PDF/DOCX downloads."""

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
import markdown as md_lib
from sqlmodel import Session

from app.daos import job_dao, llm_dao
from app.db import get_session
from app.services import profile_service, tailor_service

router = APIRouter(tags=["cv"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.post("/jobs/{job_id}/tailor", response_class=HTMLResponse)
def tailor_job_cv(request: Request, job_id: int, session: Session = Depends(get_session)):
    outcome = tailor_service.tailor_cv_for_job(session, job_id)
    versions = llm_dao.list_cv_versions_for_job(session, job_id)
    rendered_html = md_lib.markdown(outcome.version.markdown_text, extensions=["extra"]) if outcome.version else ""
    return templates.TemplateResponse(
        request=request,
        name="partials/cv_tailored_panel.html",
        context={
            "job_id": job_id,
            "outcome": outcome,
            "versions": versions,
            "rendered_html": rendered_html,
        },
        headers={"HX-Trigger": "quota-updated"},
    )


@router.get("/cv/profile/{version_id}", response_class=HTMLResponse)
def view_profile_cv_version(request: Request, version_id: int, session: Session = Depends(get_session)):
    version = llm_dao.get_profile_cv_version_by_id(session, version_id)
    if version is None:
        return HTMLResponse("Versão melhorada não encontrada.", status_code=404)
    versions = llm_dao.list_profile_cv_versions(session)
    changes = profile_service.parse_json_list(version.changes_json)
    rendered_html = md_lib.markdown(version.markdown_text, extensions=["extra"])
    return templates.TemplateResponse(
        request=request,
        name="profile_cv_version.html",
        context={
            "active_nav": "profile",
            "version": version,
            "versions": versions,
            "changes": changes,
            "rendered_html": rendered_html,
        },
    )


@router.get("/cv/profile/{version_id}/download/{fmt}")
def download_profile_cv_file(version_id: int, fmt: str, session: Session = Depends(get_session)):
    version = llm_dao.get_profile_cv_version_by_id(session, version_id)
    if version is None:
        return HTMLResponse("Versão melhorada não encontrada.", status_code=404)
    fmt_low = fmt.lower()
    if fmt_low == "pdf":
        path = Path(version.pdf_path)
        media_type = "application/pdf"
    elif fmt_low == "docx":
        path = Path(version.docx_path)
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        return HTMLResponse("Formato inválido.", status_code=400)
    if not path.exists():
        return HTMLResponse("Arquivo gerado não encontrado em disco.", status_code=404)
    return FileResponse(
        path=str(path),
        media_type=media_type,
        filename=f"curriculo_melhorado_v{version.id}.{fmt_low}",
    )


@router.post("/cv/profile/{version_id}/apply-as-base")
def apply_profile_cv_as_base(version_id: int, session: Session = Depends(get_session)):
    version = llm_dao.get_profile_cv_version_by_id(session, version_id)
    if version is None:
        return HTMLResponse("Versão melhorada não encontrada.", status_code=404)
    profile_service.update_cv_markdown(session, version.markdown_text)
    return RedirectResponse(url="/profile", status_code=303)


@router.get("/cv/{version_id}", response_class=HTMLResponse)
def view_cv_version(request: Request, version_id: int, session: Session = Depends(get_session)):
    version = llm_dao.get_cv_version_by_id(session, version_id)
    if version is None:
        return HTMLResponse("Versão de CV não encontrada.", status_code=404)
    job = job_dao.get_job_by_id(session, version.job_id)
    versions = llm_dao.list_cv_versions_for_job(session, version.job_id)
    changes = profile_service.parse_json_list(version.changes_json)
    rendered_html = md_lib.markdown(version.markdown_text, extensions=["extra"])
    return templates.TemplateResponse(
        request=request,
        name="cv_version.html",
        context={
            "active_nav": "jobs",
            "version": version,
            "job": job,
            "versions": versions,
            "changes": changes,
            "rendered_html": rendered_html,
        },
    )


@router.get("/cv/{version_id}/download/{fmt}")
def download_cv_file(version_id: int, fmt: str, session: Session = Depends(get_session)):
    version = llm_dao.get_cv_version_by_id(session, version_id)
    if version is None:
        return HTMLResponse("Versão de CV não encontrada.", status_code=404)
    fmt_low = fmt.lower()
    if fmt_low == "pdf":
        path = Path(version.pdf_path)
        media_type = "application/pdf"
    elif fmt_low == "docx":
        path = Path(version.docx_path)
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        return HTMLResponse("Formato inválido.", status_code=400)

    if not path.exists():
        return HTMLResponse("Arquivo gerado não encontrado em disco.", status_code=404)

    return FileResponse(
        path=str(path),
        media_type=media_type,
        filename=f"curriculo_vaga_{version.job_id}_v{version.id}.{fmt_low}",
    )
