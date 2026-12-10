"""DAO for Profile and CVBase entities."""

from typing import Optional

from sqlmodel import Session, select

from app.models import CVBase, Profile, utc_now


def get_profile(session: Session) -> Optional[Profile]:
    """Return the singleton candidate profile, if created."""
    return session.get(Profile, 1)


def get_or_create_profile(session: Session) -> Profile:
    """Return existing profile or initialize singleton row."""
    profile = session.get(Profile, 1)
    if profile is None:
        profile = Profile(id=1)
        session.add(profile)
        session.commit()
        session.refresh(profile)
    return profile


def save_profile(session: Session, profile: Profile) -> Profile:
    """Persist updates to the singleton profile."""
    profile.updated_at = utc_now()
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


def get_latest_cv_base(session: Session) -> Optional[CVBase]:
    """Return the most recently uploaded base CV."""
    stmt = select(CVBase).order_by(CVBase.id.desc()).limit(1)
    return session.exec(stmt).first()


def save_cv_base(session: Session, cv_base: CVBase) -> CVBase:
    """Persist a new or updated CVBase record."""
    cv_base.updated_at = utc_now()
    session.add(cv_base)
    session.commit()
    session.refresh(cv_base)
    return cv_base
