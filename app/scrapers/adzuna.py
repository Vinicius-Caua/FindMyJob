"""Adzuna Brazil official REST API plugin (requires ADZUNA_APP_ID and ADZUNA_APP_KEY)."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class AdzunaSource(JobSource):
    """Fetch Brazilian job listings from Adzuna's official REST API."""

    name = "adzuna"
    label = "Adzuna BR (API)"
    is_full_board = False
    requires_config_hint = "ADZUNA_APP_ID e ADZUNA_APP_KEY no .env"

    def is_configured(self) -> bool:
        settings = get_settings()
        return bool(settings.adzuna_app_id and settings.adzuna_app_key)

    def parse_response_json(self, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse Adzuna search JSON payload into RawJob items."""
        jobs: List[RawJob] = []
        for item in payload.get("results") or []:
            jid = item.get("id")
            title = (item.get("title") or "").strip()
            url = (item.get("redirect_url") or "").strip()
            if not jid or not title or not url:
                continue
            comp = ((item.get("company") or {}).get("display_name") or "").strip()
            loc = ((item.get("location") or {}).get("display_name") or "Brasil").strip()
            sal_min = item.get("salary_min")
            sal_max = item.get("salary_max")
            salary = None
            if sal_min and sal_max:
                salary = f"R$ {int(sal_min)} - R$ {int(sal_max)}"
            elif sal_min:
                salary = f"R$ {int(sal_min)}"

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(jid),
                    url=url,
                    apply_url=url,
                    title=title,
                    company=comp,
                    location=loc,
                    description=(item.get("description") or "").strip(),
                    salary=salary,
                    published_at=parse_iso_datetime(item.get("created")),
                    region="brasil",
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        if not self.is_configured():
            return []
        settings = get_settings()
        search_terms = [q for q in queries if q.strip()][:2] or ["desenvolvedor"]
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        seen_ids: set[str] = set()
        try:
            for term in search_terms:
                url = "https://api.adzuna.com/v1/api/jobs/br/search/1"
                resp = http_get_with_retry(
                    http,
                    url,
                    params={
                        "app_id": settings.adzuna_app_id,
                        "app_key": settings.adzuna_app_key,
                        "what": term,
                        "results_per_page": 20,
                        "content-type": "application/json",
                    },
                )
                for rj in self.parse_response_json(resp.json()):
                    if rj.external_id not in seen_ids:
                        seen_ids.add(rj.external_id)
                        collected.append(rj)
        finally:
            if own_client:
                http.close()
        return collected
