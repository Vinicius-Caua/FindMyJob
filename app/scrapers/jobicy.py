"""Jobicy public remote jobs JSON API plugin (geo=brazil and geo=latam)."""

from typing import Any, Dict, List, Optional

import httpx

from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class JobicySource(JobSource):
    """Fetch remote tech jobs for Brazil and LATAM from Jobicy API v2."""

    name = "jobicy"
    label = "Jobicy (Remoto BR/LATAM)"
    is_full_board = False

    def __init__(self, geos: Optional[List[str]] = None, count: int = 30):
        self.geos = geos or ["brazil", "latam"]
        self.count = count

    def parse_response_json(self, payload: Dict[str, Any], geo: str = "brazil") -> List[RawJob]:
        """Parse Jobicy v2 API JSON payload into RawJob items."""
        jobs: List[RawJob] = []
        for item in payload.get("jobs") or []:
            jid = item.get("id")
            title = (item.get("jobTitle") or "").strip()
            url = (item.get("url") or "").strip()
            if not jid or not title or not url:
                continue
            job_geo = (item.get("jobGeo") or geo).strip()
            sal_min = item.get("annualSalaryMin")
            sal_max = item.get("annualSalaryMax")
            curr = item.get("salaryCurrency") or "USD"
            salary = f"{curr} {sal_min}-{sal_max}/ano" if (sal_min and sal_max) else None

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(jid),
                    url=url,
                    apply_url=url,
                    title=title,
                    company=(item.get("companyName") or "").strip(),
                    location=job_geo,
                    work_mode="remoto",
                    seniority=(item.get("jobLevel") or "").strip(),
                    description=(item.get("jobDescription") or item.get("jobExcerpt") or "").strip(),
                    salary=salary,
                    published_at=parse_iso_datetime(item.get("pubDate")),
                    region="brasil" if "brazil" in job_geo.lower() else ("latam" if "latam" in job_geo.lower() or geo == "latam" else "global"),
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        seen_ids: set[str] = set()
        try:
            for geo in self.geos:
                resp = http_get_with_retry(
                    http,
                    "https://jobicy.com/api/v2/remote-jobs",
                    params={"count": self.count, "geo": geo},
                )
                for rj in self.parse_response_json(resp.json(), geo=geo):
                    if rj.external_id not in seen_ids:
                        seen_ids.add(rj.external_id)
                        collected.append(rj)
        finally:
            if own_client:
                http.close()
        return collected
