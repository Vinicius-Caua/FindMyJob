"""Gupy job source plugin via portal.gupy.io SSR __NEXT_DATA__."""

import json
import logging
import re
from typing import List, Optional
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.scrapers.robots import RobotsDisallowed
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime

logger = logging.getLogger(__name__)

NEXT_DATA_RE = re.compile(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

GUPY_WORKPLACE_MAP = {
    "remote": "remoto",
    "hybrid": "hibrido",
    "on-site": "presencial",
    "onsite": "presencial",
}


class GupySource(JobSource):
    """Collect public job listings from Gupy portal search pages."""

    name = "gupy"
    label = "Gupy"
    is_full_board = False

    def __init__(self, max_pages: Optional[int] = None, max_queries: Optional[int] = None):
        settings = get_settings()
        self.max_pages = settings.gupy_max_pages if max_pages is None else max_pages
        self.max_queries = settings.gupy_max_queries if max_queries is None else max_queries
        self.last_error = ""

    def parse_search_html(self, html_text: str) -> tuple[List[RawJob], int]:
        """Parse Gupy search SSR HTML into RawJob list and total count."""
        m = NEXT_DATA_RE.search(html_text)
        if not m:
            return [], 0
        data = json.loads(m.group(1))
        initial = data.get("props", {}).get("pageProps", {}).get("initialJobList", {})
        items = initial.get("data", []) or []
        total = int((initial.get("pagination") or {}).get("total") or len(items))

        jobs: List[RawJob] = []
        for item in items:
            job_id = item.get("id")
            title = (item.get("name") or "").strip()
            job_url = (item.get("jobUrl") or "").strip()
            if not job_id or not title or not job_url:
                continue
            city = (item.get("city") or "").strip()
            state = (item.get("state") or "").strip()
            loc_parts = [p for p in [city, state] if p]
            wp = str(item.get("workplaceType") or "").lower()
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(job_id),
                    url=job_url,
                    apply_url=job_url,
                    title=title,
                    company=(item.get("careerPageName") or "").strip(),
                    location=", ".join(loc_parts),
                    work_mode=GUPY_WORKPLACE_MAP.get(wp, wp),
                    description=(item.get("description") or "").strip(),
                    published_at=parse_iso_datetime(item.get("publishedDate")),
                    region="brasil",
                    state=state if len(state) == 2 else "",
                    city=city,
                )
            )
        return jobs, total

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        self.last_error = ""
        search_terms = [q for q in queries if q.strip()][: self.max_queries] or ["desenvolvedor"]
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        seen_ids: set[str] = set()
        delay = get_settings().gupy_delay_seconds
        blocked = False
        try:
            for term in search_terms:
                if blocked:
                    break
                encoded = quote(term.strip())
                for page in range(1, self.max_pages + 1):
                    url = f"https://portal.gupy.io/job-search/term={encoded}"
                    if page > 1:
                        url = f"{url}&page={page}"
                    try:
                        resp = http_get_with_retry(http, url, delay=delay)
                    except (httpx.HTTPError, RobotsDisallowed) as exc:
                        self.last_error = f"Gupy interrompida em '{term}': {exc}"[:220]
                        logger.warning(self.last_error)
                        blocked = True
                        break
                    page_jobs, total = self.parse_search_html(resp.text)
                    for rj in page_jobs:
                        if rj.external_id not in seen_ids:
                            seen_ids.add(rj.external_id)
                            collected.append(rj)
                    if len(page_jobs) < 12 or page * 12 >= total:
                        break
        finally:
            if own_client:
                http.close()
        return collected
