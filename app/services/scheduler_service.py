"""In-process APScheduler background job collection."""

import logging
from datetime import datetime, timedelta
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlmodel import Session

from app.config import get_settings
from app.daos import scrape_run_dao
from app.db import get_engine
from app.models import utc_now
from app.services import scraper_service

logger = logging.getLogger(__name__)


def needs_catch_up(last_finished_at: Optional[datetime], now: datetime, interval_hours: int) -> bool:
    """True when there is no finished collection or the last one is older than the interval."""
    return last_finished_at is None or now - last_finished_at > timedelta(hours=interval_hours)


def _scrape_job(trigger: str) -> None:
    try:
        with Session(get_engine()) as session:
            report = scraper_service.run_collection_tracked(session, trigger)
            if report is None:
                logger.info("Scrape (%s) skipped: another collection is running", trigger)
                return
            logger.info(
                "Scheduled scrape finished: fetched=%d new=%d updated=%d errors=%s",
                report.total_fetched,
                report.new_jobs,
                report.updated_jobs,
                list(report.errors.keys()),
            )
    except Exception:
        logger.exception("Scheduled scrape failed unexpectedly")


def _scheduled_scrape_job() -> None:
    _scrape_job("scheduled")


def _startup_scrape_job() -> None:
    _scrape_job("startup")


def _build_scheduler(tz) -> BackgroundScheduler:
    """Scheduler tolerant to the PC sleeping: late runs fire within 1 h and pile-ups coalesce."""
    return BackgroundScheduler(
        job_defaults={"misfire_grace_time": 3600, "coalesce": True},
        timezone=tz,
    )


def start_scheduler() -> Optional[BackgroundScheduler]:
    """Start periodic scraping scheduler unless disabled in tests."""
    settings = get_settings()
    if settings.testing or settings.scrape_interval_hours <= 0:
        return None
    scheduler = _build_scheduler(settings.tz)
    scheduler.add_job(
        _scheduled_scrape_job,
        "interval",
        hours=settings.scrape_interval_hours,
        id="periodic_job_scrape",
        replace_existing=True,
    )
    try:
        with Session(get_engine()) as session:
            last = scrape_run_dao.get_last_finished_run(session)
        last_at = last.finished_at if last else None
    except Exception:
        logger.exception("Could not read last collection; skipping catch-up")
        last_at = utc_now()
    if needs_catch_up(last_at, utc_now(), settings.scrape_interval_hours):
        scheduler.add_job(
            _startup_scrape_job,
            next_run_time=datetime.now(scheduler.timezone),
            id="startup_job_scrape",
            replace_existing=True,
        )
    scheduler.start()
    return scheduler
