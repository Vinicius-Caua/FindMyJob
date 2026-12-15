"""Ashby public job board API plugin."""

from typing import Any, Dict, List, Optional, Tuple

from app.scrapers.base import BoardSource, RawJob, parse_iso_datetime

RELEVANT_LOC_MARKERS = (
    "brazil", "brasil", "latam", "são paulo", "sao paulo",
    "americas", "remote", "anywhere", "worldwide",
)


class AshbySource(BoardSource):
    """Fetch public job listings from configurable Ashby company boards."""

    name = "ashby"
    label = "Ashby"
    is_full_board = True

    ats = "ashby"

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

    def board_url(self, slug: str) -> str:
        return f"https://api.ashbyhq.com/posting-api/job-board/{slug}"

    def board_params(self) -> Optional[Dict[str, object]]:
        return None

    def parse_board(self, slug: str, payload: Any) -> Tuple[List[RawJob], int]:
        return self.parse_board_json(slug, payload), len(payload.get("jobs") or [])
