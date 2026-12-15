"""DAO for the collection run log (ScrapeRun)."""

import json
from typing import TYPE_CHECKING, Optional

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
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def get_last_finished_run(session: Session) -> Optional[ScrapeRun]:
    stmt = (
        select(ScrapeRun)
        .where(ScrapeRun.finished_at.is_not(None))  # type: ignore[union-attr]
        .order_by(ScrapeRun.finished_at.desc())  # type: ignore[union-attr]
    )
    return session.exec(stmt).first()
