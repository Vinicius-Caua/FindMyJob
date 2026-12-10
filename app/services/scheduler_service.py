"""In-process APScheduler background job collection."""

import logging
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine
from app.services import scraper_service

logger = logging.getLogger(__name__)


def _scheduled_scrape_job() -> None:
    try:
        with Session(get_engine()) as session:
            report = scraper_service.run_collection(session)
            logger.info(
                "Scheduled scrape finished: fetched=%d new=%d updated=%d errors=%s",
                report.total_fetched,
                report.new_jobs,
                report.updated_jobs,
                list(report.errors.keys()),
            )
    except Exception:
        logger.exception("Scheduled scrape failed unexpectedly")


def start_scheduler() -> Optional[BackgroundScheduler]:
    """Start periodic scraping scheduler unless disabled in tests."""
    settings = get_settings()
    if settings.testing or settings.scrape_interval_hours <= 0:
        return None
    scheduler = BackgroundScheduler(timezone=settings.tz)
    scheduler.add_job(
        _scheduled_scrape_job,
        "interval",
        hours=settings.scrape_interval_hours,
        id="periodic_job_scrape",
        replace_existing=True,
    )
    scheduler.start()
    return scheduler
