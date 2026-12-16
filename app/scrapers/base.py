"""Plugin base classes, HTTP helpers, and job normalization utilities."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import html
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from bs4 import BeautifulSoup
import httpx

from app.config import DEFAULT_COMPANY_BOARDS, get_settings
from app.models import Job
from app.scrapers.robots import RobotsDisallowed, RobotsGuard, get_robots_guard

DEFAULT_USER_AGENT = "FindMyJob/1.0 (personal-local-job-aggregator; respectful-rate-limit)"

TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "jobboardsource",
    "ref",
    "source",
}

BR_STATES = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
}

BR_STATE_NAMES = {
    "acre": "AC", "alagoas": "AL", "amapá": "AP", "amapa": "AP", "amazonas": "AM",
    "bahia": "BA", "ceará": "CE", "ceara": "CE", "distrito federal": "DF",
    "brasília": "DF", "brasilia": "DF", "espírito santo": "ES", "espirito santo": "ES",
    "goiás": "GO", "goias": "GO", "maranhão": "MA", "maranhao": "MA",
    "mato grosso do sul": "MS", "mato grosso": "MT", "minas gerais": "MG",
    "belo horizonte": "MG", "pará": "PA", "para": "PA", "paraíba": "PB", "paraiba": "PB",
    "paraná": "PR", "parana": "PR", "curitiba": "PR", "pernambuco": "PE", "recife": "PE",
    "piauí": "PI", "piaui": "PI", "rio de janeiro": "RJ", "rio grande do norte": "RN",
    "natal": "RN", "rio grande do sul": "RS", "porto alegre": "RS", "rondônia": "RO",
    "rondonia": "RO", "roraima": "RR", "santa catarina": "SC", "florianópolis": "SC",
    "florianopolis": "SC", "são paulo": "SP", "sao paulo": "SP", "campinas": "SP",
    "sergipe": "SE", "tocantins": "TO", "fortaleza": "CE", "salvador": "BA",
    "goiânia": "GO", "goiania": "GO", "manaus": "AM", "vitória": "ES", "vitoria": "ES",
}


@dataclass
class RawJob:
    """Intermediate representation returned by every job source plugin."""

    source: str
    external_id: str
    url: str
    title: str
    company: str = ""
    apply_url: str = ""
    location: str = ""
    work_mode: str = ""
    seniority: str = ""
    description: str = ""
    salary: Optional[str] = None
    published_at: Optional[datetime] = None
    region: str = ""
    state: str = ""
    city: str = ""
    tags: List[str] = field(default_factory=list)


@dataclass
class BoardResult:
    """Outcome of reading one company board: ok, vazio, erro or robots."""

    slug: str
    status: str
    total: int = 0
    kept: int = 0
    error: str = ""


class JobSource(ABC):
    """Plugin interface that every job scraper/API source must implement."""

    name: str = ""
    label: str = ""
    is_full_board: bool = False
    requires_config_hint: str = ""

    def is_configured(self) -> bool:
        """Return False if optional credentials/flags are missing."""
        return True

    @abstractmethod
    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        """Fetch raw job listings for the provided search queries."""


class BoardSource(JobSource):
    """Source that reads a list of company boards on one recruiting system, one board at a time."""

    ats: str = ""
    is_full_board = True

    def __init__(self, boards: Optional[List[str]] = None):
        self.boards: List[str] = list(DEFAULT_COMPANY_BOARDS.get(self.ats, [])) if boards is None else list(boards)
        self.board_results: Dict[str, BoardResult] = {}

    @abstractmethod
    def board_url(self, slug: str) -> str:
        """Public API URL of one company board."""

    def board_params(self) -> Optional[Dict[str, object]]:
        return None

    @abstractmethod
    def parse_board(self, slug: str, payload: Any) -> Tuple[List["RawJob"], int]:
        """Return (kept jobs, total jobs on the board)."""

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List["RawJob"]:
        own_client = client is None
        http = client or create_http_client()
        self.board_results = {}
        collected: List[RawJob] = []
        try:
            for slug in self.boards:
                try:
                    resp = http_get_with_retry(http, self.board_url(slug), params=self.board_params())
                    jobs, total = self.parse_board(slug, resp.json())
                except RobotsDisallowed as exc:
                    self.board_results[slug] = BoardResult(slug=slug, status="robots", error=str(exc)[:220])
                    continue
                except Exception as exc:  # one bad board (HTTP or unexpected payload) never stops the others
                    self.board_results[slug] = BoardResult(slug=slug, status="erro", error=(str(exc) or exc.__class__.__name__)[:220])
                    continue
                status = "ok" if total > 0 else "vazio"
                self.board_results[slug] = BoardResult(slug=slug, status=status, total=total, kept=len(jobs))
                collected.extend(jobs)
        finally:
            if own_client:
                http.close()
        return collected


def create_http_client(timeout: Optional[float] = None) -> httpx.Client:
    """Create a configured httpx.Client with generic User-Agent and timeout."""
    settings = get_settings()
    return httpx.Client(
        timeout=timeout or settings.scrape_timeout_seconds,
        follow_redirects=True,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json, text/html, application/xml;q=0.9, */*;q=0.8",
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
        },
    )


REDIRECT_CODES = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 5


def _get_following_redirects(
    client: httpx.Client,
    guard: RobotsGuard,
    url: str,
    headers: Optional[Dict[str, str]],
    interval: float,
) -> httpx.Response:
    """GET following redirects by hand so every hop passes the robots guard."""
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        guard.wait_turn(current, interval)
        resp = client.get(current, headers=headers, follow_redirects=False)
        location = resp.headers.get("location")
        if resp.status_code not in REDIRECT_CODES or not location:
            return resp
        if hop == MAX_REDIRECTS:
            raise httpx.TooManyRedirects("Too many redirects", request=resp.request)
        current = str(resp.url.join(location))
        guard.check(client, current)
    return resp


def http_get_with_retry(
    client: httpx.Client,
    url: str,
    params: Optional[Dict[str, object]] = None,
    headers: Optional[Dict[str, str]] = None,
    delay: Optional[float] = None,
    max_retries: int = 2,
) -> httpx.Response:
    """GET obeying robots.txt and per-host pacing, with backoff on 429/5xx/network errors."""
    settings = get_settings()
    wait_delay = settings.scrape_delay_seconds if delay is None else delay
    guard = get_robots_guard()
    target = str(httpx.URL(url, params=params)) if params else url
    guard.check(client, target)

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        interval = wait_delay if attempt == 0 else max(wait_delay, 0.6 * (2 ** (attempt - 1)))
        try:
            resp = _get_following_redirects(client, guard, target, headers, interval)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            status = exc.response.status_code
            if attempt < max_retries and (status == 429 or status >= 500):
                continue
            raise
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt < max_retries and not isinstance(exc, httpx.TooManyRedirects):
                continue
            raise
    assert last_exc is not None
    raise last_exc


def canonicalize_url(url: str) -> str:
    """Strip tracking query params and normalize URL for deduplication."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    filtered_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_PARAMS
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse((
        parsed.scheme.lower() or "https",
        parsed.netloc.lower(),
        clean_path,
        "",
        urlencode(filtered_qs),
        "",
    ))


def clean_html_text(raw: str) -> str:
    """Unescape HTML entities and strip markup into clean readable plain text."""
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    if "<" in unescaped and ">" in unescaped:
        soup = BeautifulSoup(unescaped, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
    else:
        text = unescaped
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    compact: List[str] = []
    prev_empty = False
    for ln in lines:
        if not ln:
            if not prev_empty and compact:
                compact.append("")
                prev_empty = True
            continue
        prev_empty = False
        compact.append(ln)
    return "\n".join(compact).strip()


def detect_work_mode(raw_mode: str = "", text: str = "") -> str:
    """Normalize work mode into remoto, hibrido, presencial, or nao_informado."""
    combined = f"{raw_mode} {text}".lower()
    if any(k in combined for k in ["híbrido", "hibrido", "hybrid"]):
        return "hibrido"
    if any(k in combined for k in ["remoto", "remote", "home office", "home-office", "teletrabalho", "anywhere"]):
        return "remoto"
    if any(k in combined for k in ["presencial", "on-site", "onsite", "no escritório", "no local"]):
        return "presencial"
    return "nao_informado"


_SENIORITY_WORDS = (
    ("estagio", r"est[aá]gios?|estagi[aá]ri[oa]s?|intern(?:ship)?s?|aprendiz(?:es)?|apprentices?"),
    ("junior", r"j[uú]nior|j[uú]niores|jr|entry[ -]level|trainees?|graduates?|new grad"),
    ("pleno", r"pleno|mid[ -]level|middle|mid|intermediate"),
    ("senior", r"s[eê]nior|sr|staff|principal|lead|especialista"),
)
_SENIORITY_RES = [(lvl, re.compile(rf"\b(?:{words})\b")) for lvl, words in _SENIORITY_WORDS]
_TITLE_ROMAN = {"i": "junior", "ii": "pleno", "iii": "senior"}
_MID_SENIOR_RE = re.compile(r"\bmid[ -]senior\b")
_ASSOCIATE_RE = re.compile(r"\bassociate\b")
_MANAGEMENT_RE = re.compile(
    r"\b(?:manager|gerente|head|director|diretor[a]?|coordenador[a]?|architect|arquiteto|arquiteta)\b"
)
_TITLE_ROMAN_RE = re.compile(r"\b(i{1,3})\W*$")
_BODY_LEVELS = {
    "estagio": "estagio", "estágio": "estagio", "junior": "junior", "júnior": "junior",
    "pleno": "pleno", "mid-level": "pleno", "senior": "senior", "sênior": "senior",
}
_BODY_EXPLICIT_RE = re.compile(
    r"\b(?:vaga|n[ií]vel|posi[cç][aã]o|cargo)\s+(?:de\s+)?(est[aá]gio|j[uú]nior|pleno|s[eê]nior)\b"
    r"|\b(?:for an?|as an?|seeking an?|looking for an?)\s+(junior|mid-level|senior)\b"
)
_BODY_YEARS_RE = re.compile(
    r"(\d{1,2})(?:\s*(?:-|–|a|to)\s*\d{1,2})?\s*\+?\s*(?:anos?|years?)\s+(?:de\s+|of\s+)?(?:experi[eê]ncia|experience)"
)


def detect_seniority(raw_sen: str = "", title: str = "", text: str = "") -> str:
    """Detect seniority: level words in hint/title, then explicit phrases and years in the body."""
    head = f"{raw_sen} {title}".lower()
    title_low = (title or "").lower().strip()
    roman = _TITLE_ROMAN_RE.search(title_low)
    roman_level = _TITLE_ROMAN.get(roman.group(1)) if roman else None
    if _MID_SENIOR_RE.search(head):
        return "senior"
    for level, pattern in _SENIORITY_RES:
        if pattern.search(head):
            return level
    # Sinais fracos: só valem quando nenhuma palavra de nível casou
    # Gestão e arquitetura (só em hint/título, nunca no corpo) contam como sênior
    if _MANAGEMENT_RE.search(head):
        return "senior"
    if roman_level:
        return roman_level
    if _ASSOCIATE_RE.search(head):
        return "junior"

    body = (text or "")[:1500].lower()
    explicit = _BODY_EXPLICIT_RE.search(body)
    if explicit:
        return _BODY_LEVELS[explicit.group(1) or explicit.group(2)]
    for years in _BODY_YEARS_RE.finditer(body):
        n = int(years.group(1))
        if n > 15:  # histórico da empresa, não requisito
            continue
        return "junior" if n <= 1 else "pleno" if n <= 4 else "senior"
    return "nao_informado"


def detect_region_and_location(
    location: str = "",
    raw_region: str = "",
    raw_state: str = "",
    raw_city: str = "",
    title: str = "",
) -> tuple[str, str, str]:
    """Infer region (brasil/latam/global), UF state code, and city."""
    state = (raw_state or "").strip().upper()[:2]
    if state not in BR_STATES:
        state = ""
    city = (raw_city or "").strip()

    combined = f"{location} {raw_city} {raw_state} {title}".lower()

    if not state:
        # Look for ", SP" or "- RJ" or "/ MG"
        m = re.search(r"(?:^|[\s,/\-])([A-Z]{2})(?:$|[\s,/\-])", f"{location} {title}")
        if m and m.group(1) in BR_STATES:
            state = m.group(1)
        else:
            for name, uf in BR_STATE_NAMES.items():
                if name in combined:
                    state = uf
                    break

    if not city and location:
        first_part = re.split(r"[,/\-|]", location)[0].strip()
        if first_part and first_part.upper() not in BR_STATES and first_part.lower() not in {"brasil", "brazil", "remoto", "remote", "latam", "worldwide"}:
            city = first_part[:60]

    if raw_region in {"brasil", "latam", "global"}:
        region = raw_region
    elif state or any(k in combined for k in ["brasil", "brazil", "br ", "clt", "pj", "estágio", "estagio", "são paulo", "sao paulo", "rio de janeiro", "belo horizonte", "curitiba", "porto alegre", "florianópolis", "recife", "fortaleza", "campinas", "salvador"]):
        region = "brasil"
    elif any(k in combined for k in ["latam", "latin america", "américa latina", "america latina", "south america", "americas"]):
        region = "latam"
    else:
        region = "global"

    return region, state, city


def compute_content_hash(title: str, company: str) -> str:
    """Compute stable hash from normalized job title and company name."""
    norm_title = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    norm_comp = re.sub(r"[^a-z0-9]+", " ", (company or "").lower()).strip()
    payload = f"{norm_title}|{norm_comp}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def parse_iso_datetime(val: object) -> Optional[datetime]:
    """Parse ISO-8601 string or epoch ms into naive UTC datetime."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        ts = val / 1000.0 if val > 1e12 else float(val)
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)
    raw = str(val).strip()
    if raw.endswith(" UTC"):
        raw = raw[:-4] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception:
        return None


def normalize_raw_job(raw: RawJob) -> Job:
    """Convert a RawJob from any plugin into a normalized Job entity."""
    clean_desc = clean_html_text(raw.description)
    if raw.tags:
        tag_line = "Tags: " + ", ".join(raw.tags)
        if tag_line.lower() not in clean_desc.lower():
            clean_desc = f"{clean_desc}\n\n{tag_line}".strip()

    canon_url = canonicalize_url(raw.url)
    canon_apply = canonicalize_url(raw.apply_url) or canon_url
    work_mode = detect_work_mode(raw.work_mode, f"{raw.title} {raw.location} {clean_desc[:400]}")
    seniority_hint = (raw.seniority or "").strip()[:300]
    seniority = detect_seniority(seniority_hint, raw.title, clean_desc)
    region, state, city = detect_region_and_location(
        location=raw.location,
        raw_region=raw.region,
        raw_state=raw.state,
        raw_city=raw.city,
        title=raw.title,
    )
    location_str = (raw.location or "").strip()
    if not location_str:
        location_str = "/".join([p for p in [city, state] if p]) or ("Remoto" if work_mode == "remoto" else "Brasil" if region == "brasil" else "Global")

    return Job(
        source=raw.source,
        external_id=str(raw.external_id),
        url=canon_url,
        apply_url=canon_apply,
        title=re.sub(r"\s+", " ", raw.title).strip()[:240],
        company=re.sub(r"\s+", " ", raw.company).strip()[:160],
        region=region,
        state=state,
        city=city,
        location=location_str[:160],
        work_mode=work_mode,
        seniority=seniority,
        seniority_hint=seniority_hint,
        description=clean_desc,
        salary=(raw.salary or "").strip()[:120] or None,
        published_at=raw.published_at,
        content_hash=compute_content_hash(raw.title, raw.company),
    )
