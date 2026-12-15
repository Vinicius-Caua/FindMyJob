"""Fontes screen: per-source status rows and company boards grouped by recruiting system."""

from typing import Dict, List, Optional, Tuple

from sqlmodel import Session

from app.config import ATS_NAMES
from app.daos import company_board_dao, job_dao, scrape_run_dao
from app.models import CompanyBoard
from app.scrapers import get_registered_sources
from app.scrapers.base import JobSource

SLOW_HINTS = {"gupy": "pode levar ~1 min"}


def _status_label(src: JobSource, details: Optional[Dict[str, object]]) -> str:
    if not src.is_configured():
        return "não configurada"
    if not details:
        return "sem coleta ainda"
    error = str(details.get("error") or "")
    if "robots.txt" in error and int(details.get("fetched") or 0) == 0:
        return "bloqueada pelo robots.txt"
    if error:
        return "erro"
    return "ok"


def _row(src: JobSource, details: Optional[Dict[str, object]], open_jobs: Dict[str, int]) -> Dict[str, object]:
    d = details or {}
    return {
        "name": src.name,
        "label": src.label,
        "status_label": _status_label(src, details),
        "open_jobs": open_jobs.get(src.name, 0),
        "fetched": d.get("fetched", "—"),
        "new": d.get("new", "—"),
        "updated": d.get("updated", "—"),
        "closed": d.get("closed", "—"),
        "error": d.get("error", ""),
        "finished_at": d.get("finished_at"),
        "slow_hint": SLOW_HINTS.get(src.name, ""),
    }


def list_source_rows(session: Session) -> List[Dict[str, object]]:
    details = scrape_run_dao.get_latest_source_details(session)
    open_jobs = job_dao.count_open_by_source(session)
    return [_row(src, details.get(src.name), open_jobs) for src in get_registered_sources()]


def source_row(session: Session, name: str) -> Optional[Dict[str, object]]:
    for row in list_source_rows(session):
        if row["name"] == name:
            return row
    return None


def list_board_groups(session: Session) -> List[Tuple[str, List[CompanyBoard]]]:
    return [(ats, company_board_dao.list_boards(session, ats)) for ats in ATS_NAMES]
