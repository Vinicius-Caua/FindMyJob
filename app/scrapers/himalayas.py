"""Himalayas remote jobs JSON API plugin."""

from typing import Any, Dict, List, Optional

import httpx

from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class HimalayasSource(JobSource):
    """Fetch remote jobs from Himalayas public API."""

    name = "himalayas"
    label = "Himalayas (Remoto)"
    is_full_board = False

    def __init__(self, limit: int = 30):
        self.limit = limit

    def parse_response_json(self, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse Himalayas jobs API response."""
        jobs: List[RawJob] = []
        for item in payload.get("jobs") or []:
            url = (item.get("applicationLink") or item.get("guid") or "").strip()
            title = (item.get("title") or "").strip()
            if not url or not title:
                continue
            ext_id = str(item.get("guid") or url)
            locs = item.get("locationRestrictions") or []
            loc_str = ", ".join(str(x) for x in locs if x) or "Worldwide"
            sen_list = item.get("seniority") or []
            sen_str = " ".join(str(x) for x in sen_list)
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=ext_id,
                    url=url,
                    apply_url=url,
                    title=title,
                    company=(item.get("companyName") or "").strip(),
                    location=loc_str,
                    work_mode="remoto",
                    seniority=f"{title} {sen_str}",
                    description=(item.get("description") or item.get("excerpt") or "").strip(),
                    published_at=parse_iso_datetime(item.get("pubDate")),
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        try:
            resp = http_get_with_retry(
                http,
                "https://himalayas.app/jobs/api",
                params={"limit": self.limit},
            )
            return self.parse_response_json(resp.json())
        finally:
            if own_client:
                http.close()
