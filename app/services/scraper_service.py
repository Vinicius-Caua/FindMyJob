"""Job collection orchestration service with source failure isolation and manual import."""

from dataclasses import dataclass, field
import hashlib
import logging
import re
import threading
from datetime import datetime
from typing import Dict, List, Optional
from urllib.parse import quote_plus, urlparse

from sqlmodel import Session

from app.daos import company_board_dao, job_dao, profile_dao, scrape_run_dao
from app.config import get_settings
from app.models import Job, Profile, utc_now
from app.scrapers import get_enabled_sources
from app.scrapers.robots import RobotsDisallowed
from app.scrapers.base import BoardSource, RawJob, create_http_client, detect_seniority, normalize_raw_job
from app.services.profile_service import get_seniority_range, parse_json_list
from app.services.scoring_service import SENIORITY_RANK, apply_score, get_current_taste_profile

logger = logging.getLogger(__name__)


@dataclass
class ScrapeReport:
    """Execution summary of a collection run across sources."""

    total_fetched: int = 0
    new_jobs: int = 0
    updated_jobs: int = 0
    closed_jobs: int = 0
    source_stats: Dict[str, int] = field(default_factory=dict)
    errors: Dict[str, str] = field(default_factory=dict)
    source_details: Dict[str, Dict[str, object]] = field(default_factory=dict)


def derive_queries(profile: Profile) -> List[str]:
    """Build search keywords from profile interest tags and seniority."""
    tags = parse_json_list(profile.tags_interest_json)
    seniority_map = {
        "estagio": "estágio tecnologia",
        "junior": "desenvolvedor júnior",
        "pleno": "desenvolvedor pleno",
        "senior": "desenvolvedor sênior",
        "transicao_de_carreira": "desenvolvedor júnior",
    }
    sen_min, sen_max = get_seniority_range(profile)
    min_rank = SENIORITY_RANK.get(sen_min, 1)
    max_rank = SENIORITY_RANK.get(sen_max, 1)
    base_terms: List[str] = []
    for level in ("estagio", "junior", "pleno", "senior"):
        if level == "estagio" and sen_min == "transicao_de_carreira":
            continue
        if min_rank <= SENIORITY_RANK[level] <= max_rank:
            base_terms.append(seniority_map[level])
    room = max(0, get_settings().gupy_max_queries - len(base_terms))
    queries: List[str] = list(tags[:room])
    for base_q in base_terms:
        if base_q not in queries:
            queries.append(base_q)
    return queries or ["desenvolvedor"]


def run_collection(
    session: Session,
    source_names: Optional[List[str]] = None,
    sources_override=None,
) -> ScrapeReport:
    """Run all enabled job plugins sequentially with per-source error isolation."""
    profile = profile_dao.get_or_create_profile(session)
    taste = get_current_taste_profile(session)
    queries = derive_queries(profile)
    sources = sources_override if sources_override is not None else get_enabled_sources(source_names)
    report = ScrapeReport()

    client = create_http_client()
    try:
        for src in sources:
            detail: Dict[str, object] = {"fetched": 0, "new": 0, "updated": 0, "closed": 0, "error": "", "robots_blocked": 0}
            report.source_details[src.name] = detail
            try:
                if isinstance(src, BoardSource):
                    src.boards = company_board_dao.list_enabled_slugs(session, src.ats)
                raw_jobs = src.fetch(queries, client=client)
                partial = getattr(src, "last_error", "")
                if partial:
                    report.errors[src.name] = partial
                report.source_stats[src.name] = len(raw_jobs)
                report.total_fetched += len(raw_jobs)
                detail["fetched"] = len(raw_jobs)
                if partial and "robots.txt" in partial:
                    detail["robots_blocked"] = 1

                seen_ids: set[str] = set()
                for rj in raw_jobs:
                    seen_ids.add(str(rj.external_id))
                    job = normalize_raw_job(rj)
                    apply_score(job, profile, taste=taste)
                    candidate_seniority = job.seniority
                    saved, is_new = job_dao.upsert_job(session, job)
                    if saved.seniority != candidate_seniority:
                        apply_score(saved, profile, taste=taste)
                        job_dao.save_jobs_bulk(session, [saved])
                    if is_new:
                        report.new_jobs += 1
                        detail["new"] = int(detail["new"]) + 1
                    else:
                        report.updated_jobs += 1
                        detail["updated"] = int(detail["updated"]) + 1

                skip: set[str] = set()
                if isinstance(src, BoardSource):
                    company_board_dao.record_results(session, src.ats, src.board_results, utc_now())
                    failed = [r for r in src.board_results.values() if r.status in ("erro", "robots")]
                    skip = {f"{r.slug}:" for r in failed}
                    detail["robots_blocked"] = sum(1 for r in failed if r.status == "robots")
                    if failed:
                        report.errors[src.name] = (
                            "Empresas com falha: " + ", ".join(f"{r.slug} ({r.status})" for r in failed)
                        )[:220]
                closed = job_dao.mark_missing_jobs(
                    session,
                    source_name=src.name,
                    seen_external_ids=seen_ids,
                    is_full_board=src.is_full_board,
                    skip_prefixes=skip,
                )
                report.closed_jobs += closed
                detail["closed"] = closed
                detail["error"] = report.errors.get(src.name, "")
            except Exception as exc:
                session.rollback()
                report.errors[src.name] = str(exc)[:220]
                detail["error"] = report.errors[src.name]
                if isinstance(exc, RobotsDisallowed):
                    detail["robots_blocked"] = 1
    finally:
        client.close()

    return report


_collection_lock = threading.Lock()


def is_collection_running() -> bool:
    """True while a tracked collection holds the lock."""
    return _collection_lock.locked()


def _finish_run_safely(session: Session, run, report: ScrapeReport) -> None:
    """Close the ScrapeRun row; a failure here is logged and never masks the run's own error."""
    try:
        session.rollback()
        scrape_run_dao.finish_run(session, run, report)
    except Exception:
        logger.exception("Could not finish scrape run")
        try:
            session.rollback()
        except Exception:
            pass


def run_collection_tracked(
    session: Session,
    trigger: str,
    sources_override=None,
    source_names: Optional[List[str]] = None,
) -> Optional[ScrapeReport]:
    """Run a collection logging a ScrapeRun row; return None if another one is running."""
    if not _collection_lock.acquire(blocking=False):
        return None
    try:
        run = scrape_run_dao.start_run(session, trigger)
        report = ScrapeReport()
        try:
            report = run_collection(session, source_names=source_names, sources_override=sources_override)
        except Exception as exc:
            report.errors["_run"] = str(exc)[:220]
            _finish_run_safely(session, run, report)
            raise
        _finish_run_safely(session, run, report)
        return report
    finally:
        _collection_lock.release()


def describe_last_collection(session: Session, now: Optional[datetime] = None) -> str:
    """Header label about the latest finished collection."""
    if is_collection_running():
        return "Coletando agora…"
    run = scrape_run_dao.get_last_finished_run(session)
    if run is None or run.finished_at is None:
        return "Nenhuma coleta ainda"
    minutes = max(0, int(((now or utc_now()) - run.finished_at).total_seconds() // 60))
    if minutes < 60:
        return f"Última coleta: há {minutes} min"
    return f"Última coleta: há {minutes // 60} h"


def reclassify_all_seniority(session: Session) -> int:
    """Recompute seniority of every job from hint, title and description; return how many changed."""
    changed: List[Job] = []
    for job in job_dao.list_all_jobs(session):
        level = detect_seniority(job.seniority_hint, job.title, job.description)
        if level != job.seniority:
            job.seniority = level
            changed.append(job)
    job_dao.save_jobs_bulk(session, changed)
    return len(changed)


def create_manual_job(
    session: Session,
    title: str,
    company: str,
    url: str,
    description: str,
    location: str = "",
    work_mode: str = "",
    seniority: str = "",
    region: str = "",
    salary: str = "",
) -> Job:
    """Import a job manually (e.g. from LinkedIn, Indeed, Glassdoor, or referral)."""
    profile = profile_dao.get_or_create_profile(session)
    taste = get_current_taste_profile(session)
    clean_url = (url or "").strip() or f"https://manual.local/{hashlib.sha256((title + company).encode()).hexdigest()[:12]}"
    ext_id = hashlib.sha256(clean_url.encode("utf-8")).hexdigest()[:16]
    raw = RawJob(
        source="manual",
        external_id=ext_id,
        url=clean_url,
        apply_url=clean_url,
        title=title.strip(),
        company=company.strip(),
        location=location.strip(),
        work_mode=work_mode.strip(),
        seniority=seniority.strip(),
        description=description.strip(),
        salary=salary.strip() or None,
        region=region.strip(),
    )
    job = normalize_raw_job(raw)
    job.is_manual = True
    apply_score(job, profile, taste=taste)
    saved, _ = job_dao.upsert_job(session, job)
    return saved


URL_EXTRACT_RE = re.compile(r"https?://[^\s<>\"')\]}]+", re.IGNORECASE)
IGNORED_CHANNEL_DOMAINS = (
    "gupy.io",
    "programathor.com.br",
    "ciee.org.br",
    "greenhouse.io",
    "lever.co",
    "smartrecruiters.com",
    "ashbyhq.com",
    "remotive.com",
    "jobicy.com",
    "himalayas.app",
    "weworkremotely.com",
    "adzuna.",
    "rapidapi.com",
    "res.cloudinary.com",
    "attachments.",
    "schemas.",
    "w3.org",
)


def _classify_channel_url(url: str) -> tuple[str, str]:
    netloc = urlparse(url).netloc.lower()
    if "linkedin.com" in netloc:
        return "LinkedIn", "bg-sky-50 text-sky-800 border-sky-200"
    if "instagram.com" in netloc:
        return "Instagram", "bg-pink-50 text-pink-800 border-pink-200"
    if "youtube.com" in netloc or "youtu.be" in netloc:
        return "YouTube", "bg-rose-50 text-rose-800 border-rose-200"
    if "github.com" in netloc:
        return "GitHub", "bg-slate-100 text-slate-800 border-slate-300"
    if "x.com" in netloc or "twitter.com" in netloc:
        return "X / Twitter", "bg-slate-100 text-slate-800 border-slate-300"
    if "facebook.com" in netloc:
        return "Facebook", "bg-blue-50 text-blue-800 border-blue-200"
    if "tiktok.com" in netloc:
        return "TikTok", "bg-zinc-100 text-zinc-800 border-zinc-300"
    if "glassdoor." in netloc:
        return "Glassdoor", "bg-emerald-50 text-emerald-800 border-emerald-200"
    return "Site / Canal oficial", "bg-indigo-50 text-indigo-800 border-indigo-200"


def extract_company_channels(job: Job) -> Dict[str, List[Dict[str, str]]]:
    """Extract social/official links from job text (0 AI tokens) + company lookup shortcuts."""
    found: List[Dict[str, str]] = []
    seen_urls: set[str] = set()
    seen_labels: set[str] = set()

    raw_urls = URL_EXTRACT_RE.findall(job.description or "")
    for raw_u in raw_urls:
        clean_u = raw_u.rstrip(".,;:!?")
        low_u = clean_u.lower()
        if low_u.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")):
            continue
        netloc = urlparse(clean_u).netloc.lower()
        if not netloc or any(bad in netloc for bad in IGNORED_CHANNEL_DOMAINS):
            continue
        # Ignore direct link to the exact same job posting
        if job.url and clean_u.rstrip("/") == job.url.rstrip("/"):
            continue
        if low_u in seen_urls:
            continue
        seen_urls.add(low_u)
        label, badge_cls = _classify_channel_url(clean_u)
        seen_labels.add(label)
        found.append({"label": label, "url": clean_u, "badge_cls": badge_cls})
        if len(found) >= 8:
            break

    search_links: List[Dict[str, str]] = []
    company_clean = (job.company or "").strip()
    if company_clean and company_clean.lower() not in {"não informada", "empresa confidencial", "confidencial"}:
        q = quote_plus(company_clean)
        if "LinkedIn" not in seen_labels:
            search_links.append({
                "label": f"LinkedIn de {company_clean}",
                "url": f"https://www.linkedin.com/search/results/companies/?keywords={q}",
                "badge_cls": "bg-sky-50/70 text-sky-700 border-sky-200",
            })
        if "Glassdoor" not in seen_labels:
            search_links.append({
                "label": "Avaliações no Glassdoor",
                "url": f"https://www.google.com/search?q={quote_plus(company_clean + ' glassdoor avaliações')}",
                "badge_cls": "bg-emerald-50/70 text-emerald-700 border-emerald-200",
            })
        if "Site / Canal oficial" not in seen_labels:
            search_links.append({
                "label": f"Pesquisar site e redes",
                "url": f"https://www.google.com/search?q={quote_plus(company_clean + ' site oficial linkedin instagram')}",
                "badge_cls": "bg-slate-50 text-slate-700 border-slate-200",
            })

    return {"found": found, "search_links": search_links}
