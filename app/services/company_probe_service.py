"""Testar empresa: probe a company name on the five recruiting systems, without writing jobs."""

import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import httpx
from sqlmodel import Session

from app.config import ATS_NAMES, get_settings
from app.daos import company_board_dao
from app.scrapers import get_board_source_classes
from app.scrapers.base import create_http_client, http_get_with_retry
from app.scrapers.robots import RobotsDisallowed

MAX_CANDIDATES = 2
PROBE_INTERVAL_SECONDS = 1.0
SAMPLE_TITLES = 3


@dataclass
class ProbeResult:
    ats: str
    slug: str
    status: str  # encontrada, nao_encontrada, robots, limitado, erro
    total: int = 0
    kept: int = 0
    sample_titles: List[str] = field(default_factory=list)
    already_registered: bool = False
    error: str = ""


def slug_candidates(name: str) -> List[str]:
    """Turn a company name into at most 2 board slugs: joined words, then hyphenated words."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", plain)
    if not words:
        return []
    candidates = ["".join(words)]
    if len(words) > 1:
        candidates.append("-".join(words))
    unique: List[str] = []
    for slug in candidates:
        if slug not in unique:
            unique.append(slug)
    return unique[:MAX_CANDIDATES]


def _default_sleep(seconds: float) -> None:
    if not get_settings().testing:
        time.sleep(seconds)


def _probe_one(http: httpx.Client, ats: str, slug: str, registered: set) -> ProbeResult:
    source = get_board_source_classes()[ats](boards=[])
    result = ProbeResult(ats=ats, slug=slug, status="erro", already_registered=(ats, slug) in registered)
    try:
        resp = http_get_with_retry(
            http, source.board_url(slug), params=source.board_params(), delay=PROBE_INTERVAL_SECONDS, max_retries=0
        )
        jobs, total = source.parse_board(slug, resp.json())
    except RobotsDisallowed as exc:
        result.status, result.error = "robots", str(exc)[:220]
        return result
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code == 404:
            result.status = "nao_encontrada"
        elif code == 429:
            result.status = "limitado"
        else:
            result.error = f"HTTP {code}"
        return result
    except Exception as exc:  # network error or a payload in an unexpected shape
        result.error = (str(exc) or exc.__class__.__name__)[:220]
        return result
    result.status = "encontrada"
    result.total = total
    result.kept = len(jobs)
    result.sample_titles = [j.title for j in jobs[:SAMPLE_TITLES]]
    return result


def probe_company(
    session: Session,
    name: str,
    client: Optional[httpx.Client] = None,
    sleep: Optional[Callable[[float], None]] = None,
) -> List[ProbeResult]:
    """Try each slug candidate on each ATS; 1 s between requests, no retries, nothing written."""
    candidates = slug_candidates(name)
    if not candidates:
        return []
    pause = sleep or _default_sleep
    registered = {(b.ats, b.slug) for b in company_board_dao.list_boards(session)}
    own_client = client is None
    http = client or create_http_client()
    results: List[ProbeResult] = []
    try:
        for slug in candidates:
            for ats in ATS_NAMES:
                if results:
                    pause(PROBE_INTERVAL_SECONDS)
                results.append(_probe_one(http, ats, slug, registered))
    finally:
        if own_client:
            http.close()
    return results
