"""Ashby public job board API plugin."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import DEFAULT_ASHBY_BOARDS
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime

RELEVANT_LOC_MARKERS = (
    "brazil", "brasil", "latam", "são paulo", "sao paulo",
    "americas", "remote", "anywhere", "worldwide",
)


class AshbySource(JobSource):
    """Fetch public job listings from configurable Ashby company boards."""

    name = "ashby"
    label = "Ashby"
    is_full_board = True

    def __init__(self, boards: Optional[List[str]] = None):
        self.boards = boards or list(DEFAULT_ASHBY_BOARDS)

    def parse_board_json(self, company: str, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse Ashby job board JSON keeping BR/LATAM/Remote positions."""
        jobs: List[RawJob] = []
        for item in payload.get("jobs") or []:
            job_id = item.get("id")
            title = (item.get("title") or "").strip()
            url = (item.get("jobUrl") or item.get("applyUrl") or "").strip()
            if not job_id or not title or not url:
                continue
            loc = str(item.get("location") or "").strip()
            is_remote = bool(item.get("isRemote"))
            sec_locs = " ".join(str(x.get("location", "")) for x in (item.get("secondaryLocations") or []) if isinstance(x, dict))
            combined_loc = f"{loc} {sec_locs}".lower()
            if not is_remote and combined_loc and not any(m in combined_loc for m in RELEVANT_LOC_MARKERS):
                continue

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{company}:{job_id}",
                    url=url,
                    apply_url=(item.get("applyUrl") or url).strip(),
                    title=title,
                    company=company.title(),
                    location=loc or ("Remoto" if is_remote else ""),
                    work_mode="remoto" if is_remote else (item.get("workplaceType") or ""),
                    description=(item.get("descriptionHtml") or item.get("descriptionPlain") or "").strip(),
                    published_at=parse_iso_datetime(item.get("publishedAt")),
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        try:
            for company in self.boards:
                url = f"https://api.ashbyhq.com/posting-api/job-board/{company}"
                resp = http_get_with_retry(http, url)
                collected.extend(self.parse_board_json(company, resp.json()))
        finally:
            if own_client:
                http.close()
        return collected
