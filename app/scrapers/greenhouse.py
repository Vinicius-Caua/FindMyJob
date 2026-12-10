"""Greenhouse public job board API plugin."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import DEFAULT_GREENHOUSE_BOARDS
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime

BR_LATAM_REMOTE_MARKERS = (
    "brazil", "brasil", "são paulo", "sao paulo", "rio de janeiro", "belo horizonte",
    "curitiba", "porto alegre", "latam", "latin america", "remote", "remoto", "anywhere",
)


class GreenhouseSource(JobSource):
    """Fetch public job listings from configurable Greenhouse company boards."""

    name = "greenhouse"
    label = "Greenhouse"
    is_full_board = True

    def __init__(self, boards: Optional[List[str]] = None):
        self.boards = boards or list(DEFAULT_GREENHOUSE_BOARDS)

    def parse_board_json(self, token: str, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse Greenhouse board JSON keeping BR/LATAM/Remote positions."""
        jobs: List[RawJob] = []
        for item in payload.get("jobs") or []:
            job_id = item.get("id")
            title = (item.get("title") or "").strip()
            url = (item.get("absolute_url") or "").strip()
            loc_name = str((item.get("location") or {}).get("name") or "").strip()
            if not job_id or not title or not url:
                continue
            # Filter global boards to keep BR/LATAM/Remote relevant roles
            if loc_name and not any(m in loc_name.lower() for m in BR_LATAM_REMOTE_MARKERS):
                continue
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{token}:{job_id}",
                    url=url,
                    apply_url=url,
                    title=title,
                    company=(item.get("company_name") or token).strip(),
                    location=loc_name,
                    work_mode=loc_name,
                    description=(item.get("content") or "").strip(),
                    published_at=parse_iso_datetime(item.get("first_published") or item.get("updated_at")),
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        try:
            for token in self.boards:
                url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
                resp = http_get_with_retry(http, url, params={"content": "true"})
                collected.extend(self.parse_board_json(token, resp.json()))
        finally:
            if own_client:
                http.close()
        return collected
