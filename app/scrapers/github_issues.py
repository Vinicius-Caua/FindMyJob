"""GitHub Issues job board scraper for Brazilian tech communities."""

from datetime import datetime, timedelta, timezone
import re
from typing import Dict, List, Optional

import httpx

from app.config import DEFAULT_GITHUB_REPOS, get_settings
from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry, parse_iso_datetime

TITLE_PATTERN = re.compile(r"^\s*(?:\[([^\]]+)\]\s*)?(.+?)(?:\s+(?:na|at|@|no|em)\s+([^|\[\]]+))?$", re.I)


class GitHubIssuesSource(JobSource):
    """Fetch open job issues from active Brazilian GitHub job repositories."""

    name = "github"
    label = "GitHub Vagas"
    is_full_board = True

    def __init__(self, repos: Optional[List[str]] = None, max_inactive_days: int = 60, per_page: int = 30):
        self.repos = repos or list(DEFAULT_GITHUB_REPOS)
        self.max_inactive_days = max_inactive_days
        self.per_page = per_page

    def parse_issues(self, repo: str, issues: List[Dict], now: Optional[datetime] = None) -> List[RawJob]:
        """Convert GitHub REST API issues list into RawJob items, skipping PRs and stale repos."""
        ref_now = now or datetime.now(timezone.utc).replace(tzinfo=None)
        only_issues = [item for item in issues if "pull_request" not in item and item.get("state", "open") == "open"]
        if not only_issues:
            return []

        # Ignore repos without recent issue activity (pushed_at is unreliable for issue-only repos)
        dates = [parse_iso_datetime(i.get("created_at")) for i in only_issues]
        valid_dates = [d for d in dates if d is not None]
        if valid_dates:
            newest = max(valid_dates)
            if (ref_now - newest) > timedelta(days=self.max_inactive_days):
                return []

        jobs: List[RawJob] = []
        for item in only_issues:
            issue_num = item.get("number")
            raw_title = (item.get("title") or "").strip()
            html_url = (item.get("html_url") or "").strip()
            if not issue_num or not raw_title or not html_url:
                continue

            labels = [str(lb.get("name", "")).strip() for lb in item.get("labels", []) if isinstance(lb, dict)]
            label_text = " ".join(labels)
            m = TITLE_PATTERN.match(raw_title)
            bracket_loc = (m.group(1) or "").strip() if m else ""
            clean_title = (m.group(2) or raw_title).strip() if m else raw_title
            company = (m.group(3) or "").strip() if m else ""

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=f"{repo}#{issue_num}",
                    url=html_url,
                    apply_url=html_url,
                    title=clean_title,
                    company=company,
                    location=bracket_loc,
                    work_mode=f"{bracket_loc} {label_text}",
                    seniority=f"{raw_title} {label_text}",
                    description=(item.get("body") or "").strip(),
                    published_at=parse_iso_datetime(item.get("created_at")),
                    region="brasil",
                    tags=labels,
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        settings = get_settings()
        headers: Dict[str, str] = {"Accept": "application/vnd.github+json"}
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"

        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        try:
            for repo in self.repos:
                url = f"https://api.github.com/repos/{repo}/issues"
                resp = http_get_with_retry(
                    http,
                    url,
                    params={"state": "open", "per_page": self.per_page, "sort": "created", "direction": "desc"},
                    headers=headers,
                )
                collected.extend(self.parse_issues(repo, resp.json()))
                remaining = resp.headers.get("X-RateLimit-Remaining")
                if remaining is not None and int(remaining) <= 2:
                    break
        finally:
            if own_client:
                http.close()
        return collected
