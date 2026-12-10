"""Application tracking service: status transitions, timeline events, Kanban/Table, and >15d alert."""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlmodel import Session

from app.config import APPLICATION_STATUSES
from app.daos import application_dao, job_dao, llm_dao
from app.models import Application, utc_now

VALID_STATUS_KEYS = {k for k, _ in APPLICATION_STATUSES}
STATUS_LABELS = dict(APPLICATION_STATUSES)
STALE_DAYS_THRESHOLD = 15


def is_application_stale(app: Application, now: Optional[datetime] = None) -> bool:
    """Return True if status is 'enviada' and unchanged for more than 15 days."""
    if app.status != "enviada":
        return False
    ref_now = now or utc_now()
    ref_date = app.status_changed_at or app.applied_at or app.created_at
    return (ref_now - ref_date) > timedelta(days=STALE_DAYS_THRESHOLD)


def days_since_status_change(app: Application, now: Optional[datetime] = None) -> int:
    """Return whole days since last status change."""
    ref_now = now or utc_now()
    ref_date = app.status_changed_at or app.applied_at or app.created_at
    return max(0, (ref_now - ref_date).days)


def record_job_application(
    session: Session,
    job_id: int,
    new_status: str,
    cv_version_id: Optional[int] = None,
    note: str = "",
) -> Application:
    """Create or transition an application for a job and log timeline event."""
    if new_status not in VALID_STATUS_KEYS:
        raise ValueError(f"Status inválido: {new_status}")
    job = job_dao.get_job_by_id(session, job_id)
    if job is None:
        raise ValueError("Vaga não encontrada.")

    now = utc_now()
    existing = application_dao.get_application_by_job_id(session, job_id)
    if existing is None:
        app = Application(
            job_id=job_id,
            cv_version_id=cv_version_id,
            status=new_status,
            applied_at=now if new_status == "enviada" else None,
            status_changed_at=now,
            notes=note.strip(),
        )
        saved = application_dao.save_application(session, app)
        application_dao.add_event(session, saved.id, None, new_status, note=note or "Candidatura registrada")
        return saved

    prev_status = existing.status
    if cv_version_id is not None:
        existing.cv_version_id = cv_version_id
    if new_status == "enviada" and existing.applied_at is None:
        existing.applied_at = now
    if prev_status != new_status:
        existing.status = new_status
        existing.status_changed_at = now
    if note.strip():
        existing.notes = (existing.notes + "\n" + note.strip()).strip() if existing.notes else note.strip()

    saved = application_dao.save_application(session, existing)
    if prev_status != new_status or note.strip():
        application_dao.add_event(session, saved.id, prev_status, new_status, note=note)
    return saved


def update_application(
    session: Session,
    app_id: int,
    new_status: Optional[str] = None,
    event_note: str = "",
    notes: Optional[str] = None,
    next_action_date: Optional[str] = None,
) -> Optional[Application]:
    """Update status, notes, or next action date and record timeline event when status changes."""
    app = application_dao.get_application_by_id(session, app_id)
    if app is None:
        return None

    now = utc_now()
    prev_status = app.status
    status_changed = False

    if new_status and new_status in VALID_STATUS_KEYS and new_status != app.status:
        app.status = new_status
        app.status_changed_at = now
        if new_status == "enviada" and app.applied_at is None:
            app.applied_at = now
        status_changed = True

    if notes is not None:
        app.notes = notes.strip()
    if next_action_date is not None:
        app.next_action_date = next_action_date.strip() or None

    saved = application_dao.save_application(session, app)
    if status_changed or event_note.strip():
        application_dao.add_event(
            session,
            saved.id,
            prev_status if status_changed else saved.status,
            saved.status,
            note=event_note,
        )
    return saved


def list_enriched_applications(
    session: Session,
    status_filter: str = "",
    q: str = "",
    stale_only: bool = False,
) -> Dict[str, Any]:
    """Build enriched list, Kanban columns, and counters for /applications."""
    apps = application_dao.list_all_applications(session)
    q_low = q.strip().lower()
    enriched: List[Dict[str, Any]] = []
    stale_count = 0

    for app in apps:
        job = job_dao.get_job_by_id(session, app.job_id)
        if job is None:
            continue
        stale = is_application_stale(app)
        if stale:
            stale_count += 1
        if status_filter and app.status != status_filter:
            continue
        if stale_only and not stale:
            continue
        if q_low and q_low not in f"{job.title} {job.company} {app.notes}".lower():
            continue

        cv_ver = llm_dao.get_cv_version_by_id(session, app.cv_version_id) if app.cv_version_id else None
        events = application_dao.list_events(session, app.id)
        enriched.append(
            {
                "app": app,
                "job": job,
                "cv_version": cv_ver,
                "events": events,
                "is_stale": stale,
                "days_waiting": days_since_status_change(app),
                "status_label": STATUS_LABELS.get(app.status, app.status),
            }
        )

    kanban: Dict[str, List[Dict[str, Any]]] = {k: [] for k, _ in APPLICATION_STATUSES}
    for item in enriched:
        kanban.setdefault(item["app"].status, []).append(item)

    return {
        "items": enriched,
        "kanban": kanban,
        "statuses": APPLICATION_STATUSES,
        "status_labels": STATUS_LABELS,
        "stale_count": stale_count,
    }
