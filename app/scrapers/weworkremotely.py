"""We Work Remotely official RSS feed plugin."""

from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from typing import List, Optional

import httpx

from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry


class WeWorkRemotelySource(JobSource):
    """Fetch remote programming jobs from We Work Remotely's official RSS feed."""

    name = "weworkremotely"
    label = "WeWorkRemotely (RSS)"
    is_full_board = False

    FEED_URL = "https://weworkremotely.com/categories/remote-programming-jobs.rss"

    def parse_rss_xml(self, xml_text: str) -> List[RawJob]:
        """Parse RSS XML items into RawJob objects."""
        root = ET.fromstring(xml_text)
        jobs: List[RawJob] = []
        for item in root.findall("./channel/item"):
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            guid = (item.findtext("guid") or link).strip()
            desc = (item.findtext("description") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            region_txt = (item.findtext("region") or "Worldwide").strip()

            if not raw_title or not link:
                continue
            if ":" in raw_title:
                company, title = [p.strip() for p in raw_title.split(":", 1)]
            else:
                company, title = "", raw_title

            pub_dt = None
            if pub_raw:
                try:
                    pub_dt = parsedate_to_datetime(pub_raw).replace(tzinfo=None)
                except Exception:
                    pub_dt = None

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=guid,
                    url=link,
                    apply_url=link,
                    title=title,
                    company=company,
                    location=region_txt,
                    work_mode="remoto",
                    description=desc,
                    published_at=pub_dt,
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        try:
            resp = http_get_with_retry(http, self.FEED_URL)
            return self.parse_rss_xml(resp.text)
        finally:
            if own_client:
                http.close()
