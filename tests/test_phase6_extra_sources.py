"""Phase 6 tests: All extra ATS/API/RSS plugins with offline payloads and config guards."""

from app.config import get_settings
from app.scrapers import get_source_map
from app.scrapers.adzuna import AdzunaSource
from app.scrapers.ashby import AshbySource
from app.scrapers.base import normalize_raw_job
from app.scrapers.greenhouse import GreenhouseSource
from app.scrapers.himalayas import HimalayasSource
from app.scrapers.jobicy import JobicySource
from app.scrapers.jsearch import JSearchSource
from app.scrapers.lever import LeverSource
from app.scrapers.remotive import RemotiveSource
from app.scrapers.smartrecruiters import SmartRecruitersSource
from app.scrapers.weworkremotely import WeWorkRemotelySource


def test_greenhouse_lever_smartrecruiters_ashby_parsers():
    # Greenhouse with HTML-escaped content and location filtering
    gh_payload = {
        "jobs": [
            {
                "id": 101,
                "title": "Software Engineer Júnior",
                "company_name": "Stone",
                "absolute_url": "https://job-boards.greenhouse.io/stone/jobs/101",
                "location": {"name": "São Paulo, Brasil"},
                "first_published": "2026-12-08T10:00:00Z",
                "content": "&lt;p&gt;Python e SQL&lt;/p&gt;",
            },
            {
                "id": 102,
                "title": "US Only Onsite Role",
                "company_name": "Global",
                "absolute_url": "https://job-boards.greenhouse.io/stone/jobs/102",
                "location": {"name": "New York, NY"},
                "content": "US only",
            },
        ]
    }
    gh_raw = GreenhouseSource().parse_board_json("stone", gh_payload)
    assert len(gh_raw) == 1
    gh_job = normalize_raw_job(gh_raw[0])
    assert gh_job.region == "brasil"
    assert gh_job.state == "SP"
    assert "Python e SQL" in gh_job.description
    assert "<p>" not in gh_job.description

    # Lever
    lever_payload = [
        {
            "id": "lv-1",
            "text": "Desenvolvedor Backend Python",
            "hostedUrl": "https://jobs.lever.co/ciandt/lv-1",
            "applyUrl": "https://jobs.lever.co/ciandt/lv-1/apply",
            "country": "BR",
            "workplaceType": "remote",
            "categories": {"location": "Brazil"},
            "createdAt": 1782224973062,
            "opening": "<p>Sobre a vaga</p>",
            "descriptionBody": "<div>Python e FastAPI</div>",
            "descriptionBodyPlain": "",
        }
    ]
    lv_raw = LeverSource().parse_postings_json("ciandt", lever_payload)
    assert len(lv_raw) == 1
    lv_job = normalize_raw_job(lv_raw[0])
    assert lv_job.region == "brasil"
    assert lv_job.work_mode == "remoto"
    assert "FastAPI" in lv_job.description

    # SmartRecruiters
    sr_payload = {
        "content": [
            {
                "id": "sr-1",
                "name": "Analista de Sistemas Júnior",
                "company": {"name": "Bosch"},
                "location": {"city": "Campinas", "region": "SP", "remote": False},
                "releasedDate": "2026-12-09T12:00:00Z",
                "experienceLevel": {"label": "Entry Level"},
                "department": {"label": "IT"},
            }
        ]
    }
    sr_raw = SmartRecruitersSource().parse_postings_json("BoschGroup", sr_payload)
    assert len(sr_raw) == 1
    sr_job = normalize_raw_job(sr_raw[0])
    assert sr_job.state == "SP"
    assert sr_job.seniority == "junior"

    # Ashby
    ashby_payload = {
        "jobs": [
            {
                "id": "ab-1",
                "title": "Junior Support Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/supabase/ab-1",
                "location": "Remote - LATAM",
                "isRemote": True,
                "publishedAt": "2026-12-09T09:00:00Z",
                "descriptionPlain": "SQL and Postgres troubleshooting.",
            }
        ]
    }
    ab_raw = AshbySource().parse_board_json("supabase", ashby_payload)
    assert len(ab_raw) == 1
    ab_job = normalize_raw_job(ab_raw[0])
    assert ab_job.work_mode == "remoto"
    assert ab_job.region == "latam"


def test_adzuna_jsearch_remote_feeds_and_config_guards(monkeypatch):
    # Unconfigured by default
    assert AdzunaSource().is_configured() is False
    assert JSearchSource().is_configured() is False
    assert RemotiveSource().is_configured() is False

    monkeypatch.setenv("ADZUNA_APP_ID", "id1")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key1")
    monkeypatch.setenv("JSEARCH_RAPIDAPI_KEY", "rkey1")
    monkeypatch.setenv("ENABLE_REMOTIVE", "true")
    get_settings.cache_clear()

    assert AdzunaSource().is_configured() is True
    assert JSearchSource().is_configured() is True
    assert RemotiveSource().is_configured() is True

    adz_raw = AdzunaSource().parse_response_json(
        {
            "results": [
                {
                    "id": "az1",
                    "title": "Desenvolvedor Python",
                    "redirect_url": "https://adzuna.com.br/job/az1",
                    "company": {"display_name": "Empresa BR"},
                    "location": {"display_name": "São Paulo, SP"},
                    "salary_min": 4000,
                    "salary_max": 6000,
                    "description": "Python e Django",
                    "created": "2026-12-09T08:00:00Z",
                }
            ]
        }
    )
    assert len(adz_raw) == 1
    assert normalize_raw_job(adz_raw[0]).state == "SP"

    js_raw = JSearchSource().parse_response_json(
        {
            "data": [
                {
                    "job_id": "js1",
                    "job_title": "Backend Junior Developer",
                    "job_apply_link": "https://www.linkedin.com/jobs/view/999",
                    "employer_name": "Tech BR",
                    "job_city": "Florianópolis",
                    "job_state": "SC",
                    "job_country": "BR",
                    "job_is_remote": True,
                    "job_publisher": "LinkedIn",
                    "job_description": "Python and Docker.",
                    "job_posted_at_datetime_utc": "2026-12-09T10:00:00Z",
                }
            ]
        }
    )
    assert len(js_raw) == 1
    js_job = normalize_raw_job(js_raw[0])
    assert js_job.region == "brasil"
    assert js_job.state == "SC"
    assert "LinkedIn" in js_job.description

    jobicy_raw = JobicySource().parse_response_json(
        {
            "jobs": [
                {
                    "id": 77,
                    "jobTitle": "Junior Python Engineer",
                    "url": "https://jobicy.com/jobs/77",
                    "companyName": "RemoteCo",
                    "jobGeo": "Brazil",
                    "jobLevel": "Junior",
                    "jobDescription": "<p>Remote from Brazil</p>",
                    "pubDate": "2026-12-08T12:00:00",
                }
            ]
        },
        geo="brazil",
    )
    assert len(jobicy_raw) == 1
    assert normalize_raw_job(jobicy_raw[0]).region == "brasil"

    him_raw = HimalayasSource().parse_response_json(
        {
            "jobs": [
                {
                    "guid": "h1",
                    "title": "Python Developer",
                    "applicationLink": "https://himalayas.app/jobs/h1",
                    "companyName": "CloudInc",
                    "locationRestrictions": ["Worldwide"],
                    "seniority": ["Entry Level"],
                    "description": "Remote Python.",
                }
            ]
        }
    )
    assert len(him_raw) == 1

    wwr_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Acme Corp: Junior Backend Python</title>
        <link>https://weworkremotely.com/remote-jobs/acme-py</link>
        <guid>wwr-1</guid>
        <region>Anywhere in the World</region>
        <pubDate>Wed, 09 Dec 2026 12:00:00 +0000</pubDate>
        <description><![CDATA[<p>Python FastAPI</p>]]></description>
      </item>
    </channel></rss>"""
    wwr_raw = WeWorkRemotelySource().parse_rss_xml(wwr_xml)
    assert len(wwr_raw) == 1
    assert wwr_raw[0].company == "Acme Corp"

    rem_raw = RemotiveSource().parse_response_json(
        {
            "jobs": [
                {
                    "id": 55,
                    "title": "Junior QA",
                    "url": "https://remotive.com/remote-jobs/qa/55",
                    "company_name": "QA Labs",
                    "candidate_required_location": "Worldwide",
                    "tags": ["QA", "Python"],
                    "description": "Testing.",
                }
            ]
        }
    )
    assert len(rem_raw) == 1

    # Verify all 14 sources are registered in plugin registry
    src_map = get_source_map()
    assert len(src_map) == 14
