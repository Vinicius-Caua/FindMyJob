"""Remotive optional remote jobs API plugin (disabled by default)."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class RemotiveSource(JobSource):
    """Fetch remote jobs from Remotive public API (enabled via ENABLE_REMOTIVE=true)."""

    name = "remotive"
    label = "Remotive (Opcional)"
    is_full_board = False
    requires_config_hint = "ENABLE_REMOTIVE=true no .env"

    def is_configured(self) -> bool:
        return bool(get_settings().enable_remotive)

    def parse_response_json(self, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse Remotive API response with local tech filtering."""
        jobs: List[RawJob] = []
        for item in payload.get("jobs") or []:
            jid = item.get("id")
            title = (item.get("title") or "").strip()
            url = (item.get("url") or "").strip()
            if not jid or not title or not url:
                continue
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(jid),
                    url=url,
                    apply_url=url,
                    title=title,
                    company=(item.get("company_name") or "").strip(),
                    location=(item.get("candidate_required_location") or "Worldwide").strip(),
                    work_mode="remoto",
                    description=(item.get("description") or "").strip(),
                    salary=(item.get("salary") or "").strip() or None,
                    published_at=parse_iso_datetime(item.get("publication_date")),
                    tags=[str(t) for t in (item.get("tags") or [])],
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        if not self.is_configured():
            return []
        own_client = client is None
        http = client or create_http_client()
        try:
            resp = http_get_with_retry(http, "https://remotive.com/api/remote-jobs")
            return self.parse_response_json(resp.json())
        finally:
            if own_client:
                http.close()
