"""Phase 2 tests: Core scrapers (fixtures), isolation, deduplication, lifecycle, scoring, and FTS5 filters."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import List, Optional

import httpx

from app.daos import job_dao
from app.models import Job
from app.scrapers.base import JobSource, RawJob, canonicalize_url, normalize_raw_job
from app.scrapers.ciee import CIEESource
from app.scrapers.github_issues import GitHubIssuesSource
from app.scrapers.gupy import GupySource
from app.scrapers.programathor import ProgramathorSource
from app.services import profile_service, scraper_service

FIXTURES = Path(__file__).parent / "fixtures"


def test_parsers_with_saved_fixtures():
    # Gupy
    gupy_html = (FIXTURES / "gupy_search.html").read_text(encoding="utf-8")
    gupy_jobs, total = GupySource().parse_search_html(gupy_html)
    assert total == 2
    assert len(gupy_jobs) == 2
    assert gupy_jobs[0].company == "Fintech Brasil"
    assert canonicalize_url(gupy_jobs[0].url) == "https://fintechbr.gupy.io/job/9001"

    # GitHub Issues (skips pull_request #102)
    gh_json = json.loads((FIXTURES / "github_issues.json").read_text(encoding="utf-8"))
    gh_jobs = GitHubIssuesSource().parse_issues(
        "backend-br/vagas",
        gh_json,
        now=datetime(2026, 12, 10, tzinfo=timezone.utc).replace(tzinfo=None),
    )
    assert len(gh_jobs) == 1
    assert gh_jobs[0].external_id == "backend-br/vagas#101"
    assert gh_jobs[0].company == "Startup Legal"

    # GitHub stale repo ignored
    stale = GitHubIssuesSource(max_inactive_days=30).parse_issues(
        "old/repo",
        gh_json,
        now=datetime(2027, 6, 1, tzinfo=timezone.utc).replace(tzinfo=None),
    )
    assert stale == []

    # CIEE (filters out Padaria Central gastronomy)
    ciee_json = json.loads((FIXTURES / "ciee_response.json").read_text(encoding="utf-8"))
    ciee_jobs = CIEESource().parse_response(ciee_json, ["python"])
    assert len(ciee_jobs) == 1
    assert ciee_jobs[0].state == "MG"
    assert "Estágio" in ciee_jobs[0].title

    # Programathor
    pt_html = (FIXTURES / "programathor_jobs.html").read_text(encoding="utf-8")
    pt_jobs = ProgramathorSource().parse_listing_html(pt_html)
    assert len(pt_jobs) == 1
    assert pt_jobs[0].company == "Nuvem Tech"
    assert "Python" in pt_jobs[0].tags


class _FailingSource(JobSource):
    name = "broken"
    label = "Broken"
    is_full_board = True

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        raise RuntimeError("Simulated HTTP 500 timeout")


class _MemoryBoardSource(JobSource):
    name = "github"
    label = "GitHub"
    is_full_board = True

    def __init__(self, items: List[RawJob]):
        self.items = items

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        return self.items


def test_source_isolation_dedup_and_probably_closed_lifecycle(db_session):
    profile_service.update_profile_from_form(
        db_session,
        {
            "seniority": "junior",
            "tags_interest": "Python, FastAPI, SQL",
            "tags_avoid": "PHP",
            "work_modes": ["remoto"],
            "accepted_locations": "Brasil, SP",
        },
    )

    job1 = RawJob(
        source="github",
        external_id="repo#1",
        url="https://github.com/backend-br/vagas/issues/1?utm_source=test",
        title="Dev Python Júnior",
        company="Empresa A",
        location="Remoto, SP",
        description="Vaga Python com FastAPI e SQL.",
    )
    job2 = RawJob(
        source="github",
        external_id="repo#2",
        url="https://github.com/backend-br/vagas/issues/2",
        title="Dev PHP Sênior",
        company="Empresa B",
        location="Presencial",
        description="PHP legado sênior.",
    )
    # Duplicate of job1 via canonical url / content hash from another ID
    job1_dup = RawJob(
        source="gupy",
        external_id="999",
        url="https://github.com/backend-br/vagas/issues/1",
        title="Dev Python Júnior",
        company="Empresa A",
        location="Remoto, SP",
        description="Vaga Python com FastAPI e SQL.",
    )

    report1 = scraper_service.run_collection(
        db_session,
        sources_override=[_FailingSource(), _MemoryBoardSource([job1, job2]), _MemoryBoardSource([job1_dup])],
    )
    assert "broken" in report1.errors
    assert report1.new_jobs == 2

    all_jobs, total = job_dao.search_jobs(db_session, include_closed=True)
    assert total == 2
    # Python Junior must outscore PHP Senior
    assert all_jobs[0].title == "Dev Python Júnior"
    assert all_jobs[0].local_score > all_jobs[1].local_score
    assert "Python" in all_jobs[0].matched_tags_json
    first_seen_orig = all_jobs[1].first_seen_at

    # Run twice without job2 so full-board source marks job2 as provavelmente_encerrada
    scraper_service.run_collection(db_session, sources_override=[_MemoryBoardSource([job1])])
    scraper_service.run_collection(db_session, sources_override=[_MemoryBoardSource([job1])])

    open_jobs, open_total = job_dao.search_jobs(db_session, include_closed=False)
    assert open_total == 1
    assert open_jobs[0].external_id == "repo#1"

    all_after, total_after = job_dao.search_jobs(db_session, include_closed=True)
    assert total_after == 2
    closed_job = next(j for j in all_after if j.external_id == "repo#2")
    assert closed_job.status == "provavelmente_encerrada"
    assert closed_job.first_seen_at == first_seen_orig


def test_fts5_special_chars_region_filter_and_manual_job(client, db_session):
    global_job = normalize_raw_job(
        RawJob(
            source="github",
            external_id="g1",
            url="https://example.com/cpp",
            title="C++ Systems Engineer",
            company="Global Corp",
            location="Berlin, Germany",
            description="Low latency C++ development.",
            region="global",
        )
    )
    br_job = normalize_raw_job(
        RawJob(
            source="ciee",
            external_id="c1",
            url="https://example.com/py",
            title="Estágio Python",
            company="Banco BR",
            location="São Paulo, SP",
            description="Desenvolvimento Python e SQL.",
            region="brasil",
            state="SP",
        )
    )
    job_dao.upsert_job(db_session, global_job)
    job_dao.upsert_job(db_session, br_job)

    # FTS5 query with C++ must not crash
    cpp_hits, cpp_total = job_dao.search_jobs(db_session, q="C++")
    assert cpp_total == 1
    assert cpp_hits[0].title == "C++ Systems Engineer"

    # Region filter
    br_only, br_total = job_dao.search_jobs(db_session, region="brasil")
    assert br_total == 1
    assert br_only[0].state == "SP"

    # Manual job creation via endpoint
    resp = client.post(
        "/jobs/manual",
        data={
            "title": "Dev Júnior Backend",
            "company": "LinkedIn Import",
            "url": "https://www.linkedin.com/jobs/view/12345",
            "location": "Campinas, SP",
            "region": "brasil",
            "description": "Vaga importada manualmente com Python e SQL.",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303

    page = client.get("/jobs?region=brasil")
    assert page.status_code == 200
    assert "Dev Júnior Backend" in page.text


def test_favorites_taste_learning_and_filter(client, db_session):
    from app.services import scoring_service

    profile_service.update_profile_from_form(
        db_session,
        {"seniority": "junior", "tags_interest": "Python", "work_modes": ["remoto"]},
    )
    fav_job, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(
            RawJob(
                source="gupy",
                external_id="fav1",
                url="https://example.com/fav1",
                title="Dev Python FastAPI Docker",
                company="FavCo",
                work_mode="remoto",
                description="FastAPI, Docker, PostgreSQL, pytest e automação.",
            )
        ),
    )
    similar_job, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(
            RawJob(
                source="gupy",
                external_id="sim1",
                url="https://example.com/sim1",
                title="Backend Python Júnior",
                company="SimCo",
                work_mode="remoto",
                description="Atuação com FastAPI, Docker, PostgreSQL e pytest.",
            )
        ),
    )
    scoring_service.rescore_all_jobs(db_session)
    db_session.expire_all()
    score_before = job_dao.get_job_by_id(db_session, similar_job.id).local_score

    # Favorite fav_job via HTMX route
    fav_resp = client.post(f"/jobs/{fav_job.id}/favorite", headers={"HX-Request": "true"})
    assert fav_resp.status_code == 200
    assert "Gostei" in fav_resp.text

    db_session.expire_all()
    taste = scoring_service.get_current_taste_profile(db_session)
    assert taste.favorite_count == 1
    assert "fastapi" in taste.keywords

    score_after = job_dao.get_job_by_id(db_session, similar_job.id).local_score
    assert score_after > score_before

    # Filter only_favorites=1 returns only favorited jobs
    fav_list, fav_total = job_dao.search_jobs(db_session, only_favorites=True)
    assert fav_total == 1
    assert fav_list[0].id == fav_job.id

    jobs_page = client.get("/jobs?only_favorites=1")
    assert jobs_page.status_code == 200
    assert "Aprendizado de gostos ativo" in jobs_page.text
