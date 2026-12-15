"""DAO for Job persistence, deduplication, FTS5 search, and lifecycle tracking."""

from datetime import datetime, timedelta, timezone
import re
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import func, text
from sqlmodel import Session, col, select

from app.models import Job, utc_now
from app.scrapers.base import detect_seniority


def sanitize_fts_query(raw_query: str) -> str:
    """Convert arbitrary user text (including C++, C#, Node.js) into a safe FTS5 MATCH expression."""
    tokens = [t.strip() for t in re.split(r"\s+", (raw_query or "").strip()) if t.strip()]
    safe_parts: List[str] = []
    for tok in tokens:
        cleaned = re.sub(r'["\'*():^]', "", tok)
        # Keep only tokens that have at least one alphanumeric character
        if re.search(r"[0-9A-Za-zÀ-ÿ]", cleaned):
            safe_parts.append(f'"{cleaned}"')
    return " ".join(safe_parts)


def get_job_by_id(session: Session, job_id: int) -> Optional[Job]:
    """Return a single job by primary key."""
    return session.get(Job, job_id)


def find_existing_job(session: Session, candidate: Job) -> Optional[Job]:
    """Locate an existing job by (source, external_id), canonical URL, or content hash."""
    by_ext = session.exec(
        select(Job).where(Job.source == candidate.source, Job.external_id == candidate.external_id)
    ).first()
    if by_ext is not None:
        return by_ext

    if candidate.url:
        by_url = session.exec(select(Job).where(Job.url == candidate.url)).first()
        if by_url is not None:
            return by_url

    if candidate.content_hash:
        by_hash = session.exec(select(Job).where(Job.content_hash == candidate.content_hash)).first()
        if by_hash is not None:
            return by_hash

    return None


def upsert_job(session: Session, candidate: Job, now: Optional[datetime] = None) -> Tuple[Job, bool]:
    """Insert new job or refresh existing duplicate preserving first_seen_at."""
    ts = now or utc_now()
    existing = find_existing_job(session, candidate)
    if existing is None:
        candidate.first_seen_at = ts
        candidate.last_seen_at = ts
        candidate.missed_runs = 0
        candidate.status = "aberta"
        session.add(candidate)
        session.commit()
        session.refresh(candidate)
        return candidate, True

    existing.last_seen_at = ts
    existing.missed_runs = 0
    existing.status = "aberta"
    if candidate.description and len(candidate.description) > len(existing.description):
        existing.description = candidate.description
    if candidate.apply_url:
        existing.apply_url = candidate.apply_url
    if candidate.salary and not existing.salary:
        existing.salary = candidate.salary
    if candidate.work_mode != "nao_informado" and existing.work_mode == "nao_informado":
        existing.work_mode = candidate.work_mode
    existing.seniority_hint = candidate.seniority_hint or existing.seniority_hint
    existing.seniority = detect_seniority(existing.seniority_hint, existing.title, existing.description)
    if candidate.state and not existing.state:
        existing.state = candidate.state
    if candidate.city and not existing.city:
        existing.city = candidate.city
    existing.local_score = candidate.local_score
    existing.matched_tags_json = candidate.matched_tags_json

    session.add(existing)
    session.commit()
    session.refresh(existing)
    return existing, False


def mark_missing_jobs(
    session: Session,
    source_name: str,
    seen_external_ids: set[str],
    is_full_board: bool,
    skip_prefixes: Optional[Set[str]] = None,
) -> int:
    """Increment missed_runs for absent jobs and mark 'provavelmente_encerrada' after threshold.

    Jobs whose external_id starts with a prefix in skip_prefixes (failed or blocked boards) are left alone.
    """
    prefixes = tuple(skip_prefixes or ())
    threshold = 2 if is_full_board else 6
    stmt = select(Job).where(Job.source == source_name, Job.status == "aberta", Job.is_manual == False)  # noqa: E712
    jobs = session.exec(stmt).all()
    closed_count = 0
    for job in jobs:
        if job.external_id in seen_external_ids:
            continue
        if prefixes and job.external_id.startswith(prefixes):
            continue
        job.missed_runs += 1
        if job.missed_runs >= threshold:
            job.status = "provavelmente_encerrada"
            closed_count += 1
        session.add(job)
    session.commit()
    return closed_count


def list_all_jobs(session: Session) -> List[Job]:
    """Return all jobs in DB."""
    return list(session.exec(select(Job)).all())


def list_favorite_jobs(session: Session) -> List[Job]:
    """Return all jobs marked as favorite ordered newest-favorited first."""
    stmt = (
        select(Job)
        .where(Job.is_favorite == True)  # noqa: E712
        .order_by(Job.favorited_at.desc(), Job.id.desc())
    )
    return list(session.exec(stmt).all())


def toggle_favorite(session: Session, job_id: int) -> Optional[Job]:
    """Toggle is_favorite flag on a job and persist."""
    job = session.get(Job, job_id)
    if job is None:
        return None
    job.is_favorite = not bool(job.is_favorite)
    job.favorited_at = utc_now() if job.is_favorite else None
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def save_jobs_bulk(session: Session, jobs: List[Job]) -> None:
    """Persist updated scores/tags in bulk."""
    for job in jobs:
        session.add(job)
    session.commit()


def count_new_jobs(session: Session, since: datetime) -> int:
    """Count open jobs first seen strictly after `since`."""
    stmt = select(Job).where(Job.status == "aberta", Job.first_seen_at > since)
    return len(session.exec(stmt).all())


def search_jobs(
    session: Session,
    q: str = "",
    source: str = "",
    region: str = "",
    state: str = "",
    work_mode: str = "",
    seniority: str = "",
    tag: str = "",
    days: int = 0,
    only_new: bool = False,
    new_since: Optional[datetime] = None,
    only_favorites: bool = False,
    include_closed: bool = False,
    sort: str = "score",
    page: int = 1,
    per_page: int = 20,
) -> Tuple[List[Job], int]:
    """Query jobs with FTS5 text search, structured filters, and pagination."""
    stmt = select(Job)

    if q.strip():
        fts_expr = sanitize_fts_query(q)
        if fts_expr:
            matched_ids = session.exec(
                text("SELECT rowid FROM job_fts WHERE job_fts MATCH :expr"),
                params={"expr": fts_expr},
            ).all()
            ids = [int(r) if isinstance(r, int) else int(r[0]) for r in matched_ids]
            if not ids:
                return [], 0
            stmt = stmt.where(col(Job.id).in_(ids))
        else:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                col(Job.title).ilike(pattern)
                | col(Job.company).ilike(pattern)
                | col(Job.description).ilike(pattern)
            )

    if source:
        stmt = stmt.where(Job.source == source)
    if region:
        stmt = stmt.where(Job.region == region)
    if state:
        stmt = stmt.where(Job.state == state.upper())
    if work_mode:
        stmt = stmt.where(Job.work_mode == work_mode)
    if seniority:
        stmt = stmt.where(Job.seniority == seniority)
    if tag.strip():
        tag_pat = f"%{tag.strip()}%"
        stmt = stmt.where(
            col(Job.matched_tags_json).ilike(tag_pat)
            | col(Job.title).ilike(tag_pat)
            | col(Job.description).ilike(tag_pat)
        )
    if not include_closed:
        stmt = stmt.where(Job.status == "aberta")
    if only_favorites:
        stmt = stmt.where(Job.is_favorite == True)  # noqa: E712

    now = utc_now()
    if only_new:
        if new_since is not None:
            stmt = stmt.where(Job.first_seen_at > new_since)
        else:
            stmt = stmt.where(Job.first_seen_at >= now - timedelta(hours=24))
    elif days > 0:
        cutoff = now - timedelta(days=days)
        stmt = stmt.where(Job.first_seen_at >= cutoff)

    all_matching = list(session.exec(stmt).all())
    total = len(all_matching)

    if sort == "recent":
        all_matching.sort(
            key=lambda j: (j.published_at or j.first_seen_at, j.local_score),
            reverse=True,
        )
    else:
        all_matching.sort(
            key=lambda j: (j.local_score, j.published_at or j.first_seen_at),
            reverse=True,
        )

    offset = max(0, (page - 1) * per_page)
    return all_matching[offset : offset + per_page], total


def get_filter_facets(session: Session) -> Dict[str, List[str]]:
    """Return distinct sources and states currently stored for filter dropdowns."""
    jobs = session.exec(select(Job.source, Job.state, Job.region)).all()
    sources = sorted({row[0] for row in jobs if row[0]})
    states = sorted({row[1] for row in jobs if row[1]})
    regions = sorted({row[2] for row in jobs if row[2]})
    return {"sources": sources, "states": states, "regions": regions}


def count_open_by_source(session: Session) -> Dict[str, int]:
    """Open jobs per source in one GROUP BY query."""
    stmt = select(Job.source, func.count()).where(Job.status == "aberta").group_by(Job.source)
    return {source: int(n) for source, n in session.exec(stmt).all()}
