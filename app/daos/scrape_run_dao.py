"""DAO for the collection run log (ScrapeRun)."""

import json
from typing import TYPE_CHECKING, Dict, Optional

from sqlmodel import Session, select

from app.models import ScrapeRun, utc_now

if TYPE_CHECKING:
    from app.services.scraper_service import ScrapeReport


def start_run(session: Session, trigger: str) -> ScrapeRun:
    run = ScrapeRun(trigger=trigger, started_at=utc_now())
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def finish_run(session: Session, run: ScrapeRun, report: "ScrapeReport") -> ScrapeRun:
    run.finished_at = utc_now()
    run.new_jobs = report.new_jobs
    run.updated_jobs = report.updated_jobs
    run.closed_jobs = report.closed_jobs
    run.errors_json = json.dumps(report.errors, ensure_ascii=False)
    run.source_details_json = json.dumps(report.source_details, ensure_ascii=False)
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def get_last_finished_run(session: Session, include_tests: bool = False) -> Optional[ScrapeRun]:
    """Latest finished run; 'teste' runs (one source from the Fontes screen) are skipped by default."""
    stmt = select(ScrapeRun).where(ScrapeRun.finished_at.is_not(None))  # type: ignore[union-attr]
    if not include_tests:
        stmt = stmt.where(ScrapeRun.trigger != "teste")
    stmt = stmt.order_by(ScrapeRun.finished_at.desc())  # type: ignore[union-attr]
    return session.exec(stmt).first()


def get_latest_source_details(session: Session) -> Dict[str, Dict[str, object]]:
    """Per source, the details of the newest finished run (any trigger) that read it."""
    stmt = (
        select(ScrapeRun)
        .where(ScrapeRun.finished_at.is_not(None))  # type: ignore[union-attr]
        .order_by(ScrapeRun.finished_at.desc())  # type: ignore[union-attr]
        .limit(50)
    )
    merged: Dict[str, Dict[str, object]] = {}
    for run in session.exec(stmt).all():
        try:
            details = json.loads(run.source_details_json or "{}")
        except ValueError:
            continue
        for name, values in details.items():
            if name not in merged and isinstance(values, dict):
                merged[name] = {**values, "finished_at": run.finished_at}
    return merged
