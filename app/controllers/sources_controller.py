"""Fontes screen: per-source results, Testar button and company boards."""

import re
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from app.config import ATS_NAMES
from app.daos import company_board_dao
from app.db import get_session
from app.scrapers.base import create_http_client
from app.services import company_probe_service, scraper_service, sources_service

SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
MAX_COMPANY_CHARS = 80

router = APIRouter(prefix="/sources", tags=["sources"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.get("", response_class=HTMLResponse)
def view_sources(request: Request, session: Session = Depends(get_session)):
    return templates.TemplateResponse(
        request=request,
        name="sources.html",
        context={
            "active_nav": "sources",
            "rows": sources_service.list_source_rows(session),
            "board_groups": sources_service.list_board_groups(session),
        },
    )


@router.post("/company-test", response_class=HTMLResponse)
def company_test(request: Request, company: str = Form(""), session: Session = Depends(get_session)):
    company = (company or "")[:MAX_COMPANY_CHARS]
    results = []
    if company_probe_service.slug_candidates(company):
        client = create_http_client()
        try:
            results = company_probe_service.probe_company(session, company, client=client)
        finally:
            client.close()
    return templates.TemplateResponse(
        request=request,
        name="partials/company_probe.html",
        context={"company": company.strip(), "results": results},
    )


@router.post("/boards", response_class=HTMLResponse)
def add_board(ats: str = Form(""), slug: str = Form(""), session: Session = Depends(get_session)):
    if ats not in ATS_NAMES or not SLUG_RE.fullmatch(slug):
        return HTMLResponse("Sistema ou empresa inválida", status_code=400)
    board = company_board_dao.add_board(session, ats, slug, origin="usuario")
    if not board.enabled:  # an explicit add turns a disabled board back on
        company_board_dao.set_enabled(session, board.id, True)
    return HTMLResponse(f'<span class="text-emerald-700 text-xs font-medium">Adicionada: {ats}/{slug}. Entra na próxima coleta.</span>')


@router.post("/{name}/test", response_class=HTMLResponse)
def test_source(request: Request, name: str, session: Session = Depends(get_session)):
    if sources_service.source_row(session, name) is None:
        raise HTTPException(status_code=404, detail="Fonte desconhecida")
    report = scraper_service.run_collection_tracked(session, "teste", source_names=[name])
    row = sources_service.source_row(session, name)
    notice = "Coleta em andamento, tente depois" if report is None else ""
    return templates.TemplateResponse(
        request=request, name="partials/source_row.html", context={"row": row, "notice": notice}
    )


@router.post("/boards/{board_id}/toggle", response_class=HTMLResponse)
def toggle_board(request: Request, board_id: int, session: Session = Depends(get_session)):
    board = company_board_dao.get_board(session, board_id)
    if board is None:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")
    board = company_board_dao.set_enabled(session, board_id, not board.enabled)
    return templates.TemplateResponse(request=request, name="partials/board_row.html", context={"board": board})


@router.post("/boards/{board_id}/delete", response_class=HTMLResponse)
def delete_board(board_id: int, session: Session = Depends(get_session)):
    if company_board_dao.get_board(session, board_id) is None:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")
    if not company_board_dao.delete_board(session, board_id):
        return HTMLResponse("Empresas padrão só podem ser desligadas", status_code=400)
    return HTMLResponse("")
