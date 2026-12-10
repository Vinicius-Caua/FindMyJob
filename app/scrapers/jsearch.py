"""JSearch (RapidAPI Google for Jobs) official API plugin for LinkedIn/Indeed/Glassdoor/BR boards."""

from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime


class JSearchSource(JobSource):
    """Fetch Google for Jobs listings (LinkedIn, Indeed, Glassdoor, etc.) via RapidAPI JSearch."""

    name = "jsearch"
    label = "JSearch (LinkedIn/Indeed/Glassdoor)"
    is_full_board = False
    requires_config_hint = "JSEARCH_RAPIDAPI_KEY no .env"

    def is_configured(self) -> bool:
        return bool(get_settings().jsearch_rapidapi_key)

    def parse_response_json(self, payload: Dict[str, Any]) -> List[RawJob]:
        """Parse JSearch JSON data array into RawJob items."""
        jobs: List[RawJob] = []
        for item in payload.get("data") or []:
            jid = item.get("job_id")
            title = (item.get("job_title") or "").strip()
            apply_link = (item.get("job_apply_link") or item.get("job_google_link") or "").strip()
            if not jid or not title or not apply_link:
                continue
            city = (item.get("job_city") or "").strip()
            state = (item.get("job_state") or "").strip()
            country = (item.get("job_country") or "").strip().upper()
            loc_str = ", ".join(p for p in [city, state, country] if p)
            is_remote = bool(item.get("job_is_remote"))
            publisher = (item.get("job_publisher") or "").strip()
            desc = (item.get("job_description") or "").strip()
            if publisher:
                desc = f"Publicado originalmente em: {publisher}\n\n{desc}".strip()

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(jid),
                    url=apply_link,
                    apply_url=apply_link,
                    title=title,
                    company=(item.get("employer_name") or "").strip(),
                    location=loc_str or ("Remoto" if is_remote else "Brasil"),
                    work_mode="remoto" if is_remote else "",
                    description=desc,
                    published_at=parse_iso_datetime(item.get("job_posted_at_datetime_utc")),
                    region="brasil" if country == "BR" else "",
                    state=state if len(state) == 2 else "",
                    city=city,
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        if not self.is_configured():
            return []
        settings = get_settings()
        top_q = " ".join([q for q in queries if q.strip()][:2]) or "desenvolvedor"
        own_client = client is None
        http = client or create_http_client()
        try:
            resp = http_get_with_retry(
                http,
                "https://jsearch.p.rapidapi.com/search",
                params={
                    "query": f"{top_q} Brazil",
                    "page": "1",
                    "num_pages": "1",
                    "country": "br",
                },
                headers={
                    "X-RapidAPI-Key": settings.jsearch_rapidapi_key,
                    "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
                },
            )
            return self.parse_response_json(resp.json())
        finally:
            if own_client:
                http.close()
