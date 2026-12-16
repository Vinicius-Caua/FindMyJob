"""robots.txt guard (RFC 9309) applied to every collection request."""

import math
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import httpx

from app.config import get_settings

AGENT_TOKEN = "findmyjob"
MAX_ROBOTS_BYTES = 512000
MAX_CRAWL_DELAY_SECONDS = 60.0
OK_TTL_SECONDS = 86400
FAILURE_TTL_SECONDS = 600


class RobotsDisallowed(Exception):
    """Raised when robots.txt forbids a URL. Not an httpx.HTTPError, so never retried."""

    def __init__(self, url: str):
        self.url = url
        super().__init__(f"bloqueado pelo robots.txt: {url}")


def _compile(pattern: str) -> "re.Pattern[str]":
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""))


@dataclass
class RobotsRules:
    """Rules of the group that applies to FindMyJob."""

    rules: List[Tuple[bool, str, "re.Pattern[str]"]] = field(default_factory=list)
    crawl_delay: Optional[float] = None
    deny_all: bool = False

    def allows(self, path_and_query: str) -> bool:
        if self.deny_all:
            return False
        best_len = -1
        best_allow = True
        for allow, pattern, regex in self.rules:
            if not regex.match(path_and_query):
                continue
            length = len(pattern)
            if length > best_len or (length == best_len and allow):
                best_len, best_allow = length, allow
        return best_allow


def parse_robots(text: str, agent: str = AGENT_TOKEN) -> RobotsRules:
    """Parse robots.txt keeping the group for `agent`, else `*`; garbage parses to no rules."""
    groups: List[Tuple[List[str], List[Tuple[str, str]]]] = []
    agents: List[str] = []
    lines: List[Tuple[str, str]] = []
    last_was_agent = False
    for raw in (text or "").lstrip("\ufeff").splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if not last_was_agent:
                agents, lines = [], []
                groups.append((agents, lines))
            agents.append(value.lower())
            last_was_agent = True
        elif key in ("allow", "disallow", "crawl-delay"):
            if groups:
                lines.append((key, value))
            last_was_agent = False

    agent = agent.lower()
    selected = [g for g in groups if agent in g[0]] or [g for g in groups if "*" in g[0]]
    result = RobotsRules()
    for _, group_lines in selected:
        for key, value in group_lines:
            if key == "crawl-delay":
                try:
                    delay = float(value)
                except ValueError:
                    continue
                if not math.isfinite(delay) or delay < 0:
                    continue
                if delay > MAX_CRAWL_DELAY_SECONDS:
                    # Honoring a longer delay would stall the collection; skip the host instead.
                    result.deny_all = True
                result.crawl_delay = min(delay, MAX_CRAWL_DELAY_SECONDS)
            elif value:
                result.rules.append((key == "allow", value, _compile(value)))
    return result


def _default_fetch(client: httpx.Client, url: str) -> Tuple[int, str]:
    try:
        with client.stream("GET", url, follow_redirects=True) as resp:
            body = bytearray()
            for chunk in resp.iter_bytes():
                body.extend(chunk)
                if len(body) >= MAX_ROBOTS_BYTES:
                    break
            return resp.status_code, bytes(body[:MAX_ROBOTS_BYTES]).decode("utf-8", "replace")
    except httpx.HTTPError:
        return 0, ""


def _default_sleep(seconds: float) -> None:
    if get_settings().testing:
        return
    time.sleep(seconds)


class RobotsGuard:
    """Per-host robots.txt cache plus Crawl-delay pacing."""

    def __init__(
        self,
        fetch: Optional[Callable[[httpx.Client, str], Tuple[int, str]]] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Optional[Callable[[float], None]] = None,
    ):
        self._fetch = fetch or _default_fetch
        self._clock = clock
        self._sleep = sleep or _default_sleep
        self._cache: Dict[str, Tuple[RobotsRules, float]] = {}
        self._last_request: Dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _split(url: str) -> Tuple[str, str]:
        u = httpx.URL(url)
        origin = f"{u.scheme}://{u.netloc.decode('ascii', 'replace')}"
        return origin, u.raw_path.decode("ascii", "replace") or "/"

    def _rules_for(self, client: httpx.Client, origin: str) -> RobotsRules:
        now = self._clock()
        with self._lock:
            cached = self._cache.get(origin)
        if cached and cached[1] > now:
            return cached[0]
        self.wait_turn(f"{origin}/robots.txt", 0.0)
        status, text = self._fetch(client, f"{origin}/robots.txt")
        if status == 429:
            # Rate-limited: treat like a server error instead of "no robots.txt".
            rules, ttl = RobotsRules(deny_all=True), FAILURE_TTL_SECONDS
        elif 200 <= status < 300:
            rules, ttl = parse_robots(text), OK_TTL_SECONDS
        elif 400 <= status < 500:
            rules, ttl = RobotsRules(), OK_TTL_SECONDS
        elif 300 <= status < 400:
            rules, ttl = RobotsRules(), OK_TTL_SECONDS
        else:
            rules, ttl = RobotsRules(deny_all=True), FAILURE_TTL_SECONDS
        with self._lock:
            self._cache[origin] = (rules, now + ttl)
        return rules

    def check(self, client: httpx.Client, url: str) -> None:
        origin, path = self._split(url)
        if path == "/robots.txt":
            return
        if not self._rules_for(client, origin).allows(path):
            raise RobotsDisallowed(url)

    def wait_turn(self, url: str, min_interval: float) -> None:
        origin, _ = self._split(url)
        with self._lock:
            cached = self._cache.get(origin)
            last = self._last_request.get(origin)
        crawl = cached[0].crawl_delay if cached else None
        needed = max(min_interval, crawl or 0.0)
        if last is not None:
            elapsed = self._clock() - last
            if elapsed < needed:
                self._sleep(needed - elapsed)
        with self._lock:
            self._last_request[origin] = self._clock()


_guard: Optional[RobotsGuard] = None


def get_robots_guard() -> RobotsGuard:
    global _guard
    if _guard is None:
        _guard = RobotsGuard()
    return _guard


def set_robots_guard(guard: Optional[RobotsGuard]) -> None:
    """Replace the process guard (tests); None resets to a fresh default."""
    global _guard
    _guard = guard
