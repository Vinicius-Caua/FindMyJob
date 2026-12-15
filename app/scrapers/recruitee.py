"""Recruitee public offers API plugin (<slug>.recruitee.com)."""

from typing import Any, List, Tuple

from app.scrapers.base import BoardSource, RawJob, parse_iso_datetime

LATAM_MARKERS = ("brazil", "brasil", "latam", "latin america")


class RecruiteeSource(BoardSource):
    """Fetch public offers of Recruitee companies, keeping Brazil/LATAM/remote roles."""

    name = "recruitee"
    label = "Recruitee"
    ats = "recruitee"

    def board_url(self, slug: str) -> str:
        return f"https://{slug}.recruitee.com/api/offers/"

    def parse_board(self, slug: str, payload: Any) -> Tuple[List[RawJob], int]:
        items = payload.get("offers") or [] if isinstance(payload, dict) else []
        jobs: List[RawJob] = []
        for item in items:
            offer_id = item.get("id")
            title = (item.get("title") or "").strip()
            url = (item.get("careers_url") or "").strip()
            if not offer_id or not title or not url:
                continue
            location = str(item.get("location") or "").strip()
            is_br = str(item.get("country_code") or "").upper() == "BR"
            remote = bool(item.get("remote"))
            if not (remote or is_br or any(m in location.lower() for m in LATAM_MARKERS)):
                continue
            if remote:
                work_mode = "remoto"
            elif item.get("hybrid"):
                work_mode = "hibrido"
            else:
                work_mode = location
            description = "\n\n".join(x for x in (item.get("description") or "", item.get("requirements") or "") if x)
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{slug}:{offer_id}",
                    url=url,
                    apply_url=(item.get("careers_apply_url") or url).strip(),
                    title=title,
                    company=(item.get("company_name") or slug).strip(),
                    location=location,
                    work_mode=work_mode,
                    description=description.strip(),
                    published_at=parse_iso_datetime(item.get("published_at")),
                    region="brasil" if is_br else "",
                    city=str(item.get("city") or ""),
                )
            )
        return jobs, len(items)
