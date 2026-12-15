"""Controller for AI usage metrics, cache hit rates, and live model checks."""

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from app.config import get_settings
from app.daos import llm_dao
from app.db import get_session
from app.llm.gemini import GeminiClient
from app.services import scraper_service, usage_service

router = APIRouter(prefix="/usage", tags=["usage"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.get("", response_class=HTMLResponse)
def view_usage(request: Request, session: Session = Depends(get_session)):
    settings = get_settings()
    day_start_utc = usage_service.get_local_day_start_utc()
    metrics = llm_dao.get_usage_metrics(session, day_start_utc=day_start_utc)
    quota = usage_service.get_quota_status(session)
    return templates.TemplateResponse(
        request=request,
        name="usage.html",
        context={
            "active_nav": "usage",
            "settings": settings,
            "metrics": metrics,
            "quota": quota,
            "live_models": None,
            "models_error": "",
        },
    )


@router.get("/header-widget", response_class=HTMLResponse)
def header_quota_widget(request: Request, session: Session = Depends(get_session)):
    quota = usage_service.get_quota_status(session)
    return templates.TemplateResponse(
        request=request,
        name="partials/header_quota.html",
        context={
            "quota": quota,
            "last_collection_label": scraper_service.describe_last_collection(session),
        },
    )


@router.post("/models", response_class=HTMLResponse)
def check_live_models(request: Request, session: Session = Depends(get_session)):
    settings = get_settings()
    day_start_utc = usage_service.get_local_day_start_utc()
    metrics = llm_dao.get_usage_metrics(session, day_start_utc=day_start_utc)
    quota = usage_service.get_quota_status(session)
    live_models = None
    models_error = ""
    if not settings.gemini_api_key:
        models_error = "Configure GEMINI_API_KEY no arquivo .env para consultar models.list()."
    else:
        try:
            live_models = GeminiClient().list_models()
        except Exception as exc:
            models_error = f"Erro ao consultar models.list(): {exc}"

    return templates.TemplateResponse(
        request=request,
        name="usage.html",
        context={
            "active_nav": "usage",
            "settings": settings,
            "metrics": metrics,
            "quota": quota,
            "live_models": live_models,
            "models_error": models_error,
        },
    )
