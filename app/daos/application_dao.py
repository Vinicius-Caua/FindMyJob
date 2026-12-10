"""DAO for Application and ApplicationEvent timeline persistence."""

from typing import List, Optional

from sqlmodel import Session, select

from app.models import Application, ApplicationEvent, utc_now


def get_application_by_id(session: Session, app_id: int) -> Optional[Application]:
    """Return Application by primary key."""
    return session.get(Application, app_id)


def get_application_by_job_id(session: Session, job_id: int) -> Optional[Application]:
    """Return Application associated with a job, if any."""
    stmt = select(Application).where(Application.job_id == job_id)
    return session.exec(stmt).first()


def list_all_applications(session: Session) -> List[Application]:
    """Return all applications ordered by most recent update."""
    stmt = select(Application).order_by(Application.updated_at.desc(), Application.id.desc())
    return list(session.exec(stmt).all())


def save_application(session: Session, application: Application) -> Application:
    """Persist Application record."""
    application.updated_at = utc_now()
    session.add(application)
    session.commit()
    session.refresh(application)
    return application


def add_event(
    session: Session,
    application_id: int,
    previous_status: Optional[str],
    new_status: str,
    note: str = "",
) -> ApplicationEvent:
    """Append an immutable timeline event."""
    ev = ApplicationEvent(
        application_id=application_id,
        previous_status=previous_status,
        new_status=new_status,
        note=note.strip(),
    )
    session.add(ev)
    session.commit()
    session.refresh(ev)
    return ev


def list_events(session: Session, application_id: int) -> List[ApplicationEvent]:
    """Return chronological timeline events for an application."""
    stmt = (
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id == application_id)
        .order_by(ApplicationEvent.created_at.asc(), ApplicationEvent.id.asc())
    )
    return list(session.exec(stmt).all())
