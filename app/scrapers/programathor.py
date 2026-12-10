"""Programathor HTML job board plugin."""

import re
from typing import List, Optional

from bs4 import BeautifulSoup
import httpx

from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry


class ProgramathorSource(JobSource):
    """Scrape public tech job cards from Programathor (robots.txt & ToS compliant)."""

    name = "programathor"
    label = "ProgramaThor"
    is_full_board = False

    def __init__(self, urls: Optional[List[str]] = None):
        self.urls = urls or [
            "https://programathor.com.br/jobs",
            "https://programathor.com.br/jobs-city/remoto",
        ]

    def parse_listing_html(self, html_text: str) -> List[RawJob]:
        """Extract job cards from Programathor listing HTML."""
        soup = BeautifulSoup(html_text, "html.parser")
        cards = soup.select("div.cell-list")
        jobs: List[RawJob] = []
        for card in cards:
            link = card.select_one("a[href^='/jobs/']")
            if not link:
                continue
            href = link.get("href", "").strip()
            m = re.search(r"/jobs/(\d+)", href)
            if not m:
                continue
            ext_id = m.group(1)
            full_url = f"https://programathor.com.br{href}"

            title_el = card.select_one("h3")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title:
                continue

            meta_spans = [sp.get_text(" ", strip=True) for sp in card.select(".cell-list-content-icon span")]
            company = meta_spans[0] if len(meta_spans) >= 1 else ""
            location = meta_spans[1] if len(meta_spans) >= 2 else ""
            salary = ""
            seniority_hint = ""
            for txt in meta_spans[2:]:
                if "R$" in txt or "salário" in txt.lower():
                    salary = txt
                if any(s in txt.lower() for s in ["estágio", "estagio", "júnior", "junior", "pleno", "sênior", "senior"]):
                    seniority_hint = f"{seniority_hint} {txt}".strip()

            tags = [tg.get_text(" ", strip=True) for tg in card.select(".tag-list span, .cell-list-content .tag-list")]
            if not tags:
                tags = [tg.get_text(" ", strip=True) for tg in card.select("span.tag-list")]

            desc_lines = [p for p in [f"Empresa: {company}" if company else "", f"Local/Modelo: {location}" if location else ""] if p]
            if meta_spans[2:]:
                desc_lines.append("Detalhes: " + " | ".join(meta_spans[2:]))

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=ext_id,
                    url=full_url,
                    apply_url=full_url,
                    title=title,
                    company=company,
                    location=location,
                    work_mode=location,
                    seniority=f"{title} {seniority_hint}",
                    description="\n".join(desc_lines),
                    salary=salary or None,
                    region="brasil",
                    tags=tags,
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        seen_ids: set[str] = set()
        try:
            for url in self.urls:
                resp = http_get_with_retry(http, url)
                for rj in self.parse_listing_html(resp.text):
                    if rj.external_id not in seen_ids:
                        seen_ids.add(rj.external_id)
                        collected.append(rj)
        finally:
            if own_client:
                http.close()
        return collected
