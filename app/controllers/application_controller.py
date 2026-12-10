"""Controller for job applications Kanban, table, status transitions, and timeline."""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from app.db import get_session
from app.services import application_service

router = APIRouter(prefix="/applications", tags=["applications"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.get("", response_class=HTMLResponse)
def list_applications(
    request: Request,
    status: str = "",
    q: str = "",
    stale_only: str = "",
    view: str = "kanban",
    session: Session = Depends(get_session),
):
    only_stale = stale_only in ("1", "true", "on")
    data = application_service.list_enriched_applications(
        session,
        status_filter=status.strip(),
        q=q.strip(),
        stale_only=only_stale,
    )
    return templates.TemplateResponse(
        request=request,
        name="applications.html",
        context={
            "active_nav": "applications",
            "view_mode": "table" if view == "table" else "kanban",
            "filters": {"status": status, "q": q, "stale_only": only_stale},
            **data,
        },
    )


@router.post("/job/{job_id}")
def register_job_application(
    job_id: int,
    status: str = Form("salva"),
    cv_version_id: Optional[str] = Form(None),
    note: str = Form(""),
    redirect_to: str = Form("detail"),
    session: Session = Depends(get_session),
):
    cv_id = int(cv_version_id) if cv_version_id and cv_version_id.isdigit() else None
    application_service.record_job_application(
        session=session,
        job_id=job_id,
        new_status=status,
        cv_version_id=cv_id,
        note=note,
    )
    target = "/applications" if redirect_to == "applications" else f"/jobs/{job_id}"
    return RedirectResponse(url=target, status_code=303)


@router.post("/{app_id}/status")
def change_status(
    app_id: int,
    status: str = Form(...),
    event_note: str = Form(""),
    view: str = Form("kanban"),
    session: Session = Depends(get_session),
):
    application_service.update_application(
        session=session,
        app_id=app_id,
        new_status=status,
        event_note=event_note,
    )
    return RedirectResponse(url=f"/applications?view={view}", status_code=303)


@router.post("/{app_id}/notes")
def update_notes(
    app_id: int,
    notes: str = Form(""),
    next_action_date: str = Form(""),
    view: str = Form("kanban"),
    session: Session = Depends(get_session),
):
    application_service.update_application(
        session=session,
        app_id=app_id,
        notes=notes,
        next_action_date=next_action_date,
    )
    return RedirectResponse(url=f"/applications?view={view}", status_code=303)
