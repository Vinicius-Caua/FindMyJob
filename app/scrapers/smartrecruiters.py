"""SmartRecruiters public postings API plugin filtered by country=br."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import DEFAULT_SMARTRECRUITERS_COMPANIES
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class SmartRecruitersSource(JobSource):
    """Fetch public Brazilian openings from SmartRecruiters company APIs."""

    name = "smartrecruiters"
    label = "SmartRecruiters"
    is_full_board = True

    def __init__(self, companies: Optional[List[str]] = None, limit: int = 50):
        self.companies = companies or list(DEFAULT_SMARTRECRUITERS_COMPANIES)
        self.limit = limit

    def parse_postings_json(self, company: str, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse SmartRecruiters content array into RawJob items."""
        jobs: List[RawJob] = []
        for item in payload.get("content") or []:
            pid = item.get("id")
            title = (item.get("name") or "").strip()
            if not pid or not title:
                continue
            loc = item.get("location") or {}
            city = (loc.get("city") or "").strip()
            region_code = (loc.get("region") or "").strip()
            loc_str = ", ".join(p for p in [city, region_code, "Brasil"] if p)
            comp_name = ((item.get("company") or {}).get("name") or company).strip()
            ref_url = f"https://jobs.smartrecruiters.com/{company}/{pid}"
            exp_level = ((item.get("experienceLevel") or {}).get("label") or "").strip()
            dept = ((item.get("department") or {}).get("label") or "").strip()
            desc = "\n".join(p for p in [f"Departamento: {dept}" if dept else "", f"Nível: {exp_level}" if exp_level else ""] if p)
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{company}:{pid}",
                    url=ref_url,
                    apply_url=ref_url,
                    title=title,
                    company=comp_name,
                    location=loc_str,
                    work_mode="remoto" if loc.get("remote") else "",
                    seniority=f"{title} {exp_level}",
                    description=desc,
                    published_at=parse_iso_datetime(item.get("releasedDate")),
                    region="brasil",
                    city=city,
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        try:
            for company in self.companies:
                url = f"https://api.smartrecruiters.com/v1/companies/{company}/postings"
                resp = http_get_with_retry(http, url, params={"country": "br", "limit": self.limit})
                collected.extend(self.parse_postings_json(company, resp.json()))
        finally:
            if own_client:
                http.close()
        return collected
