"""Lever public job postings API plugin."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import DEFAULT_LEVER_SITES
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class LeverSource(JobSource):
    """Fetch public job listings from configurable Lever company sites."""

    name = "lever"
    label = "Lever"
    is_full_board = True

    def __init__(self, sites: Optional[List[str]] = None):
        self.sites = sites or list(DEFAULT_LEVER_SITES)

    def parse_postings_json(self, site: str, postings: List[Dict[str, Any]]) -> List[RawJob]:
        """Parse Lever postings array into RawJob items."""
        jobs: List[RawJob] = []
        for item in postings:
            job_id = item.get("id")
            title = (item.get("text") or "").strip()
            hosted_url = (item.get("hostedUrl") or "").strip()
            if not job_id or not title or not hosted_url:
                continue

            cats = item.get("categories") or {}
            loc = (cats.get("location") or "").strip()
            country = (item.get("country") or "").strip().upper()
            workplace = (item.get("workplaceType") or "").strip()

            sections: List[str] = []
            for key in ("opening", "descriptionBody", "description"):
                val = (item.get(key) or "").strip()
                if val and val not in sections:
                    sections.append(val)
            for lst in item.get("lists") or []:
                if isinstance(lst, dict):
                    hdr = lst.get("text") or ""
                    cnt = lst.get("content") or ""
                    if hdr or cnt:
                        sections.append(f"{hdr}\n{cnt}".strip())
            if item.get("additional"):
                sections.append(str(item["additional"]).strip())

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{site}:{job_id}",
                    url=hosted_url,
                    apply_url=(item.get("applyUrl") or hosted_url).strip(),
                    title=title,
                    company=site.upper() if len(site) <= 4 else site.title(),
                    location=loc,
                    work_mode=f"{workplace} {loc}",
                    description="\n\n".join(sections),
                    published_at=parse_iso_datetime(item.get("createdAt")),
                    region="brasil" if country == "BR" else "",
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        try:
            for site in self.sites:
                url = f"https://api.lever.co/v0/postings/{site}"
                resp = http_get_with_retry(http, url, params={"mode": "json"})
                data = resp.json()
                if isinstance(data, list):
                    collected.extend(self.parse_postings_json(site, data))
        finally:
            if own_client:
                http.close()
        return collected
