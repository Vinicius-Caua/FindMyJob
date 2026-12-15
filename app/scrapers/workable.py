"""Workable public widget API plugin (apply.workable.com)."""

from typing import Any, Dict, List, Optional, Tuple

from app.scrapers.base import BoardSource, RawJob, parse_iso_datetime

BR_LATAM_MARKERS = ("brazil", "brasil", "são paulo", "sao paulo", "latam", "latin america")


class WorkableSource(BoardSource):
    """Fetch public jobs of Workable company accounts, keeping Brazil/LATAM/remote roles."""

    name = "workable"
    label = "Workable"
    ats = "workable"

    def board_url(self, slug: str) -> str:
        return f"https://apply.workable.com/api/v1/widget/accounts/{slug}"

    def board_params(self) -> Optional[Dict[str, object]]:
        return {"details": "true"}

    def parse_board(self, slug: str, payload: Any) -> Tuple[List[RawJob], int]:
        items = (payload or {}).get("jobs") or [] if isinstance(payload, dict) else []
        company = (payload.get("name") if isinstance(payload, dict) else "") or slug
        jobs: List[RawJob] = []
        for item in items:
            code = str(item.get("shortcode") or item.get("code") or "").strip()
            title = (item.get("title") or "").strip()
            url = (item.get("url") or item.get("shortlink") or "").strip()
            if not code or not title or not url:
                continue
            country = str(item.get("country") or "")
            location = ", ".join(x for x in (str(item.get("city") or ""), str(item.get("state") or ""), country) if x)
            remote = bool(item.get("telecommuting"))
            if not remote and not any(m in location.lower() for m in BR_LATAM_MARKERS):
                continue
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{slug}:{code}",
                    url=url,
                    apply_url=(item.get("application_url") or url).strip(),
                    title=title,
                    company=str(company).strip(),
                    location=location,
                    work_mode="remoto" if remote else location,
                    description=(item.get("description") or "").strip(),
                    published_at=parse_iso_datetime(item.get("published_on") or item.get("created_at")),
                    region="brasil" if country.lower() in ("brazil", "brasil") else "",
                )
            )
        return jobs, len(items)
