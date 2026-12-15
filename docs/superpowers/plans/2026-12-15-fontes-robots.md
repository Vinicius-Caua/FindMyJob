# Fontes novas com trava de robots.txt: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every collection request obeys `robots.txt`. Company boards live in the database, with per-company failure isolation. Workable and Recruitee become sources. A "Fontes" screen shows per-source results and has "Testar" and "Testar empresa".

**Architecture:**
- A `RobotsGuard` (`app/scrapers/robots.py`) sits inside `http_get_with_retry`, which is the single exit point for scraper HTTP.
- A `BoardSource` base class gives Greenhouse, Lever, Ashby, Workable and Recruitee a shared per-board loop that records a `BoardResult` for each board.
- The `company_board` table holds the board list for each PC, and `run_collection` injects it into the sources.
- `scrape_run.source_details_json` stores per-source numbers, and the new `/sources` screen reads them.

**Tech Stack:** FastAPI, SQLModel/SQLite (WAL), Jinja2 + HTMX, httpx, APScheduler, pytest. Python 3.12.

**Spec:** `docs/superpowers/specs/2026-12-15-fontes-robots-design.md`

## Global Constraints

**Identity and robots rules**
- User-Agent stays exactly `FindMyJob/1.0 (personal-local-job-aggregator; respectful-rate-limit)`.
- The robots group token is `findmyjob`, matched without regard to case. If no group names it, use `*`. If neither exists, everything is allowed.
- Rule matching follows RFC 9309:
  - the path compared includes the query;
  - `*` matches any sequence and `$` anchors the end;
  - the longest match wins, and `Allow` wins a tie;
  - an empty `Disallow:` blocks nothing.

**Robots cache and limits**
- 2xx is parsed and cached 24 h. 4xx allows everything, cached 24 h.
- 5xx, timeout or network error blocks the host for 10 minutes. Read at most 512000 bytes of `robots.txt`.
- Redirects are followed by hand, up to 5 hops, and each hop passes the guard.
- Before each request to a host, wait `max(delay of the request, Crawl-delay)` since the last request to that host. This also applies to retries.
- With `settings.testing`, nothing sleeps unless a test injects a sleep function.

**Fixed strings and names**
- Block exception: `RobotsDisallowed`. Message: `bloqueado pelo robots.txt: <url>`. It is not an `httpx.HTTPError`, so it is never retried.
- No production setting disables the guard. Tests replace it with `set_robots_guard(...)`.
- Names fixed by the spec: `RobotsGuard`, `RobotsDisallowed`, `company_board`, `source_details_json`, `skip_prefixes`.
- Board statuses: `ok`, `erro`, `robots`, `vazio`. Board origins: `padrao`, `usuario`. The ATS names are `greenhouse`, `lever`, `ashby`, `workable` and `recruitee`.

**Seeding, closing jobs and the "teste" trigger**
- The seed never re-enables a board the person disabled. Default boards can be disabled, never deleted.
- `skip_prefixes` covers only boards whose status is `erro` or `robots`. A disabled board's jobs close by the normal missed-runs rule.
- A run with `trigger="teste"` never counts as "última coleta", so `get_last_finished_run` ignores it.

**"Testar empresa"**
- At most 2 slug candidates × 5 ATS.
- `max_retries=0`, and at least 1 s between API requests.
- It never writes jobs.

**UI strings (pt-BR, exact)**
- `Fontes`, `Testar`, `Testar empresa`, `Adicionar`
- `Já cadastrada`, `Não encontrada`, `Bloqueado pelo robots.txt`, `Limitado pelo site, tente mais tarde`
- `Coleta em andamento, tente depois`, `Empresas padrão só podem ser desligadas`

**Project rules**
- No new dependencies. Schema changes are idempotent ALTERs in `app/db.py::init_db`.
- Layers: `controllers/` → `services/` → `daos/`. Sources never open a DB session.
- Tests:
  - put new tests in `tests/test_phase8_*.py`;
  - make no real network calls (`httpx.MockTransport`);
  - run with `.venv/bin/python -m pytest -q` from the worktree, using Python 3.12 (system Python 3.14 breaks SQLModel).
- Commits: Portuguese `prefixo: descrição`, one line, no `Co-Authored-By`.
- Never open `data/` or `data-backup-*` databases. Never run docker. Live checks use a scratch DB.

## Review Focus

1. **A source that calls `client.get` directly bypasses the guard.** Every scraper request must go through `http_get_with_retry`. Task 1 pins this with a source-text test.
2. **A redirect to another host** (Recruitee renames a subdomain, for example `dock` to `stichtingdock`) must pass the guard for the new host. Task 1 tests this.
3. **Garbage `robots.txt`** (HTML, binary or huge) must not raise, and must not block silently either. It parses to "no rules", so everything is allowed. Task 1 tests this.
4. **Odd company names in "Testar empresa"** ("Itaú Unibanco", "C&A Modas", empty or only spaces) must give sane slugs or a friendly message. Task 8 tests this.
5. **"Testar" while the scheduled collection runs** must answer "Coleta em andamento, tente depois", not hang or error. Task 7 tests this.

---

### Task 1: Trava de robots

**Files:**
- Create: `app/scrapers/robots.py`
- Modify: `app/scrapers/base.py` (`http_get_with_retry`, `parse_iso_datetime`)
- Modify: `app/scrapers/gupy.py` (catch `RobotsDisallowed`)
- Modify: `tests/conftest.py` (autouse allow-all guard)
- Test: `tests/test_phase8_robots.py`

**Interfaces:**
- Produces:
  - `class RobotsDisallowed(Exception)`, with attribute `url: str` and `str(exc) == f"bloqueado pelo robots.txt: {url}"`.
  - `class RobotsRules` with `allows(path_and_query: str) -> bool` and attribute `crawl_delay: Optional[float]`.
  - `parse_robots(text: str, agent: str = "findmyjob") -> RobotsRules`.
  - `class RobotsGuard`, with `__init__(self, fetch: Optional[Callable[[httpx.Client, str], Tuple[int, str]]] = None, clock: Callable[[], float] = time.monotonic, sleep: Optional[Callable[[float], None]] = None)`.
  - `RobotsGuard.check(self, client: httpx.Client, url: str) -> None` raises `RobotsDisallowed`.
  - `RobotsGuard.wait_turn(self, url: str, min_interval: float) -> None`.
  - `get_robots_guard() -> RobotsGuard` and `set_robots_guard(guard: Optional[RobotsGuard]) -> None`. `None` resets to a fresh default.
  - `parse_iso_datetime` also accepts `"2026-12-10 13:24:56 UTC"`.

**How the guard and the base client behave:**
- `RobotsGuard` defaults:
  - `fetch` does `client.get(robots_url)`. It returns `(status_code, text[:512000])`, or `(0, "")` on `httpx.HTTPError`.
  - `sleep=None` means `time.sleep`, skipped when `get_settings().testing`. An injected sleep is always called.
- `check` passes `https://host/robots.txt` without fetching it.
- Cache key: scheme + host. TTL 86400 s for 2xx and 4xx results, 600 s for status 0 and 5xx results.
- `wait_turn` computes `needed = max(min_interval, crawl_delay or 0)`. If less than `needed` has passed since the last request to that host, it sleeps the remainder. Then it records `clock()` as the host's last request time.
- `http_get_with_retry` changes:
  1. Build the full URL with `httpx.URL(url, params=params)`.
  2. `guard.check` that URL.
  3. Each attempt calls `guard.wait_turn(full_url, delay_for_attempt)`. That is `wait_delay` on the first attempt and `max(wait_delay, 0.6 * 2 ** attempt)` on retries. It replaces the current `time.sleep` calls.
  4. Send with `follow_redirects=False`. On 301, 302, 303, 307 or 308 with a `Location`, resolve it against the current URL, `check` and `wait_turn` it, and repeat, up to 5 hops. More than 5 hops raises `httpx.TooManyRedirects`.
  5. `RobotsDisallowed` propagates without retry.

- [ ] **Step 1: Write failing tests** in `tests/test_phase8_robots.py`.

The `parse_robots` cases, as `(robots text, path, expected allows)`:

```python
CASES = [
    ("User-agent: *\nDisallow: /api/\nAllow: /api/public\n", "/api/public/x", True),
    ("User-agent: *\nDisallow: /api/\nAllow: /api/public\n", "/api/x", False),
    ("User-agent: *\nDisallow: /api/\n", "/", True),
    ("User-agent: findmyjob\nDisallow: /a\n\nUser-agent: *\nDisallow: /\n", "/b", True),
    ("User-agent: findmyjob\nDisallow: /a\n\nUser-agent: *\nDisallow: /\n", "/a", False),
    ("User-agent: FindMyJob\nDisallow: /x\n", "/x", False),
    ("User-agent: LinkedInBot\nAllow: /v1/companies/\n\nUser-agent: *\nDisallow: /\n", "/v1/companies/BoschGroup/postings", False),
    ("User-agent: *\nDisallow: /*.json$\n", "/x.json", False),
    ("User-agent: *\nDisallow: /*.json$\n", "/x.json?a=1", True),
    ("User-agent: *\nDisallow: /*.json$\n", "/x.jsonp", True),
    ("User-agent: *\nAllow: /p\nDisallow: /p\n", "/p", True),
    ("User-agent: *\nDisallow:\n", "/anything", True),
    ("User-agent: *\nDisallow: /search?q=\n", "/search?q=x", False),
    ("User-agent: *\nDisallow: /search?q=\n", "/search", True),
    ("User-agent: a\nUser-agent: *\nDisallow: /z\n", "/z", False),
    ("# c\nUser-agent: * # x\nDisallow: /q # y\n", "/q", False),
    ("\x00\xff<html>garbage</html>\nDisallow /x", "/x", True),
    ("User-agent: other\nDisallow: /\n", "/x", True),
]
```

The other tests:
- `parse_robots("User-agent: *\nCrawl-delay: 2\n").crawl_delay == 2.0`.
- Guard with `fetch` returning `(404, "")`: two `check` calls on the same host call `fetch` once.
- Guard with `fetch` returning `(503, "")` and a fake clock:
  - `check` raises `RobotsDisallowed`;
  - at clock +599 it raises without refetching;
  - at +601 it refetches.
- Guard with `(200, "User-agent: *\nDisallow: /x")`:
  - `check(client, "https://h.example/x")` raises with `str(exc) == "bloqueado pelo robots.txt: https://h.example/x"`;
  - after clock +86401, `fetch` is called again.
- `check(client, "https://h.example/robots.txt")` never calls `fetch`.
- `wait_turn` with an injected sleep recorder, robots `Crawl-delay: 3` and `min_interval=1`:
  - two immediate calls on the same host record one sleep of ≈3.0;
  - a call on another host records none.
- `http_get_with_retry` with a guard that disallows `/s?q=`:
  - calling `url="https://h.example/s", params={"q": "a"}` raises `RobotsDisallowed`;
  - the `MockTransport` handler is never called.
- `http_get_with_retry` redirect:
  - the handler returns 302 `Location: https://other.example/y`;
  - the guard disallows `other.example` (its fetch returns `(200, "User-agent: *\nDisallow: /")` for that host);
  - result: `RobotsDisallowed`, and the handler saw only the first host.
- `RobotsDisallowed` is not retried: the guard's fetch is called once and the handler zero times.
- Gupy: with a guard that disallows `portal.gupy.io`, `GupySource().fetch(["python"], client=mock)` returns `[]`. Its `last_error` starts with `"Gupy interrompida em"` and contains `"robots.txt"`.
- `parse_iso_datetime("2026-12-10 13:24:56 UTC") == datetime(2026, 12, 10, 13, 24, 56)`.
- Source-text guard: no file in `app/scrapers/` other than `base.py` and `robots.py` contains `client.get(` or `http.get(` or `httpx.get(`.

**Notes on the guard and on the phase 7 retry tests:**
- `wait_turn` uses the `Crawl-delay` of the host's cached rules. Tests call `check` first, so the rules are loaded.
- The default sleep must look up `time.sleep` at call time. The phase 7 tests monkeypatch `base.time.sleep`, which is the same `time` module.
- Under the per-host rule, the first request to a host has no previous request, so it does not sleep.
- Update `tests/test_phase7_gupy.py::test_retry_backoff_respects_min_delay`, or the test with the same body that asserts `sleeps[0] == 1.0`: the first request records no sleep, and the retry records one sleep `>= 0.99`, which is `max(1.0, 0.6)` minus the time already elapsed.
- `test_retry_backoff_works_without_delay` keeps `sleeps == []`.

- [ ] **Step 2: Add the autouse fixture** `_allow_all_robots` to `tests/conftest.py`. It calls `set_robots_guard(RobotsGuard(fetch=lambda client, url: (404, "")))` before each test and `set_robots_guard(None)` after.
- [ ] **Step 3: Run** `.venv/bin/python -m pytest tests/test_phase8_robots.py -q`. Expected: FAIL (`ModuleNotFoundError: app.scrapers.robots`).
- [ ] **Step 4: Implement** `app/scrapers/robots.py`, the `http_get_with_retry` changes, the `parse_iso_datetime` " UTC" suffix, and the Gupy `except (httpx.HTTPError, RobotsDisallowed)`.
- [ ] **Step 5: Run** the full suite: `.venv/bin/python -m pytest -q`. Expected: all pass, 117 existing plus the new ones.
- [ ] **Step 6: Commit:** `git commit -m "feat: trava de robots.txt em toda requisição de coleta"`

### Task 2: SmartRecruiters e Remotive saem

**Files:**
- Delete: `app/scrapers/smartrecruiters.py`, `app/scrapers/remotive.py`
- Modify: `app/scrapers/__init__.py`, `app/config.py` (drop `DEFAULT_SMARTRECRUITERS_COMPANIES` and `enable_remotive`), `app/db.py` (closing migration), `tests/test_phase6_extra_sources.py` (drop the parts for these two sources), `.env.example` (drop `ENABLE_REMOTIVE`)
- Test: `tests/test_phase8_fontes_removidas.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `get_registered_sources()` no longer lists `smartrecruiters` or `remotive`.

**Migration:** runs on every `init_db`. It is idempotent by nature, because no new rows of these sources can appear:

```sql
UPDATE job SET status = 'provavelmente_encerrada'
WHERE source IN ('smartrecruiters', 'remotive') AND status = 'aberta'
  AND is_favorite = 0 AND id NOT IN (SELECT job_id FROM application);
```

- [ ] **Step 1: Write failing tests.**
  - `{s.name for s in get_registered_sources()}` contains neither name.
  - Migration, using `db_session`:
    - insert open jobs: smartrecruiters plain; smartrecruiters favorite; smartrecruiters with an `Application(job_id=...)`; remotive plain; greenhouse plain;
    - call `init_db(get_engine())`;
    - the two plain removed-source jobs become `provavelmente_encerrada`; the favorite, the one with an application, and greenhouse stay `aberta`;
    - a second `init_db` changes nothing.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_fontes_removidas.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Keep `IGNORED_CHANNEL_DOMAINS` in `scraper_service.py` as is.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "feat: remove SmartRecruiters e Remotive, bloqueadas pelo robots.txt"`

### Task 3: Tabela de empresas com semente

**Files:**
- Modify: `app/models.py` (`CompanyBoard`), `app/scrapers/base.py` (`BoardResult`), `app/config.py` (new defaults, `DEFAULT_COMPANY_BOARDS`, `CocoaHeadsBrasil/vagas`), `app/db.py` (seed call)
- Create: `app/daos/company_board_dao.py`
- Test: `tests/test_phase8_empresas.py`

**Interfaces:**
- Produces:
  - **Model.** `CompanyBoard` (table `company_board`, `UniqueConstraint("ats", "slug", name="uq_company_board_ats_slug")`), with fields:
    - `id: Optional[int]` (primary key);
    - `ats: str` (indexed);
    - `slug: str`;
    - `enabled: bool = True`;
    - `origin: str = "padrao"`;
    - `last_status: str = ""`, `last_error: str = ""`;
    - `last_total: int = 0`, `last_kept: int = 0`;
    - `last_checked_at: Optional[datetime] = None`.
  - **`BoardResult`** in `base.py`: `@dataclass BoardResult(slug: str, status: str, total: int = 0, kept: int = 0, error: str = "")`.
  - **Config:**
    - `ATS_NAMES = ("greenhouse", "lever", "ashby", "workable", "recruitee")`;
    - `DEFAULT_COMPANY_BOARDS: Dict[str, List[str]]` maps greenhouse, lever and ashby to the existing lists, and workable and recruitee to `[]`.
  - **DAO** `company_board_dao`:
    - `seed_defaults(session, defaults: Dict[str, List[str]]) -> int`, which returns how many it inserted;
    - `list_boards(session, ats: Optional[str] = None) -> List[CompanyBoard]`, ordered by ats then slug;
    - `list_enabled_slugs(session, ats: str) -> List[str]`;
    - `get_board(session, board_id: int) -> Optional[CompanyBoard]`;
    - `add_board(session, ats: str, slug: str, origin: str = "usuario") -> CompanyBoard`, which returns the existing row unchanged if present;
    - `set_enabled(session, board_id: int, enabled: bool) -> Optional[CompanyBoard]`;
    - `delete_board(session, board_id: int) -> bool`, which deletes only `origin == "usuario"`;
    - `record_results(session, ats: str, results: Dict[str, BoardResult], now: datetime) -> None`, which updates `last_*` on the matching rows and ignores slugs that are not in the table.

**New defaults (exact):**
- Greenhouse gains `btgpactual`, `clara`, `jusbrasil`, `incognia`.
- Ashby gains `nubank`.
- Lever gains `swile`, `starkbank`.
- `DEFAULT_GITHUB_REPOS` gains `CocoaHeadsBrasil/vagas`.

**Seed:** `init_db` calls `seed_defaults(session, DEFAULT_COMPANY_BOARDS)` after the migrations, in its own `Session(target)`.

- [ ] **Step 1: Write failing tests.**
  - After the `isolated_env` setup:
    - `list_enabled_slugs(s, "greenhouse")` contains `btgpactual`, `clara`, `jusbrasil`, `incognia` and `stone`;
    - ashby contains `nubank`; lever contains `swile` and `starkbank`;
    - workable and recruitee are `[]`.
  - Disable `stone`, run `init_db` again: `stone` is still disabled, and the row count is unchanged.
  - `delete_board` on a `padrao` row returns `False` and the row remains. On an `add_board(..., "usuario")` row it returns `True`.
  - `add_board` twice with the same `(ats, slug)` returns the same id.
  - `record_results` sets `last_status`, `last_total`, `last_kept`, `last_error` and `last_checked_at`, and ignores an unknown slug.
  - `"CocoaHeadsBrasil/vagas" in DEFAULT_GITHUB_REPOS`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_empresas.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "feat: empresas dos sistemas de recrutamento no banco com semente padrão"`

### Task 4: Falha isolada por empresa

**Files:**
- Modify: `app/scrapers/base.py` (`BoardSource`), `app/scrapers/greenhouse.py`, `app/scrapers/lever.py`, `app/scrapers/ashby.py`, `app/daos/job_dao.py` (`skip_prefixes`), `app/services/scraper_service.py` (inject boards, record results)
- Test: `tests/test_phase8_falha_por_empresa.py`

**Interfaces:**
- Consumes: `BoardResult`, `company_board_dao.list_enabled_slugs`, `company_board_dao.record_results` (Task 3); `RobotsDisallowed` (Task 1).
- Produces:
  - `class BoardSource(JobSource)` with:
    - class attrs `ats: str = ""` and `is_full_board = True`;
    - `__init__(self, boards: Optional[List[str]] = None)`. `None` means the config default list. It sets `self.boards` and `self.board_results: Dict[str, BoardResult] = {}`;
    - abstract `board_url(self, slug: str) -> str`;
    - `board_params(self) -> Optional[Dict[str, object]]`, which returns `None` by default;
    - abstract `parse_board(self, slug: str, payload: Any) -> Tuple[List[RawJob], int]`, returning the kept jobs and the total on the board;
    - `fetch(self, queries, client=None) -> List[RawJob]`, implemented once in the base.
  - `GreenhouseSource`, `LeverSource` and `AshbySource` become `BoardSource` subclasses with `ats` set to their name. They keep `parse_board_json` and `parse_postings_json` unchanged, because the phase 6 tests call them.
  - `job_dao.mark_missing_jobs(session, source_name, seen_external_ids, is_full_board, skip_prefixes: Optional[Set[str]] = None) -> int`. Open jobs whose `external_id` starts with any prefix are left untouched.

**`BoardSource.fetch` loop:**
1. Reset `board_results`.
2. For each slug, call `http_get_with_retry(http, self.board_url(slug), params=self.board_params())`, then `parse_board`.
3. Record the result:

   | Outcome | `status` | `error` |
   |---|---|---|
   | Board read, `total > 0` | `ok` | — |
   | Board read, `total == 0` | `vazio` | — |
   | `RobotsDisallowed` | `robots` | `str(exc)[:220]` |
   | `httpx.HTTPError` or `ValueError` | `erro` | `str(exc)[:220]` |

4. Continue with the next slug.

**`run_collection` for each `BoardSource`:**
1. Set `src.boards = company_board_dao.list_enabled_slugs(session, src.ats)`.
2. After the fetch, call `record_results(session, src.ats, src.board_results, utc_now())`.
3. Set `skip = {f"{slug}:" for slugs with status erro or robots}`.
4. If any board failed, set `report.errors[src.name] = ("Empresas com falha: " + ", ".join(f"{slug} ({status})" for each))[:220]`.
5. Call `mark_missing_jobs(..., skip_prefixes=skip)`.

- [ ] **Step 1: Write failing tests.**
  - Greenhouse with `boards=["ok1", "dead", "ok2"]` and a `MockTransport` that returns 404 for `/v1/boards/dead/jobs` and a two-job payload for the others (one São Paulo job, one Berlin job):
    - jobs from `ok1` and `ok2` come back;
    - `board_results["dead"].status == "erro"`;
    - `board_results["ok1"]` has `status == "ok"`, `total == 2` and `kept == 1`.
  - A guard that disallows `/v1/boards/blocked/` gives `board_results["blocked"].status == "robots"`.
  - A board payload `{"jobs": []}` gives `vazio`.
  - `mark_missing_jobs` with open jobs `dead:1` and `ok1:9`, `seen=set()`, `is_full_board=True` and `skip_prefixes={"dead:"}`: `dead:1` keeps `missed_runs == 0`, and `ok1:9` gets `missed_runs == 1`.
  - Integration:
    - seed the DB (automatic) and disable `stone`;
    - use a `GreenhouseSource` subclass whose `fetch` calls `super().fetch(queries, client=mock_client)`, passed via `run_collection(session, sources_override=[src])`;
    - the handler never sees `/v1/boards/stone/jobs`;
    - the `company_board` rows for requested boards have `last_checked_at` set;
    - a 404 board makes `report.errors["greenhouse"]` start with `"Empresas com falha: "` and include the slug.
  - Disabled board decision (spec 7.7, item 3): an open job `stone:1` from the disabled `stone`, with `missed_runs = 1` before the run, becomes `provavelmente_encerrada` after one run.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_falha_por_empresa.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS, phase 6 parser tests included.
- [ ] **Step 5: Commit:** `git commit -m "feat: falha isolada por empresa e vagas de empresa com erro não encerram"`

### Task 5: Fontes Workable e Recruitee

**Files:**
- Create: `app/scrapers/workable.py`, `app/scrapers/recruitee.py`, `tests/fixtures/workable_account.json`, `tests/fixtures/recruitee_offers.json`
- Modify: `app/scrapers/__init__.py` (register both; add `get_board_source_classes() -> Dict[str, Type[BoardSource]]`, keyed by `ats`, covering all 5)
- Test: `tests/test_phase8_workable_recruitee.py`

**Interfaces:**
- Consumes: `BoardSource` (Task 4).
- Produces: `WorkableSource` and `RecruiteeSource`, with `name == ats` and labels `"Workable"` and `"Recruitee"`; and `get_board_source_classes()`.

**Payloads:**
- **Workable.**
  - URL: `https://apply.workable.com/api/v1/widget/accounts/{slug}`, with `board_params() == {"details": "true"}`.
  - Payload: `{"name": str, "jobs": [...]}`.
  - Job fields used: `shortcode`, `title`, `url`, `application_url`, `country`, `city`, `state`, `telecommuting`, `description`, `published_on`.
  - Keep a job when `telecommuting` is true, or `f"{country} {city} {state}"` contains a Brasil/LATAM marker.
  - `external_id = f"{slug}:{shortcode}"`; `company = payload.get("name") or slug`; `region = "brasil"` when the country is Brazil or Brasil.
  - **This shape is not confirmed live, because Workable throttled the probe on 15/12.** Read every field with `.get`. Task 9 confirms it against a real account.
- **Recruitee.**
  - URL: `https://{slug}.recruitee.com/api/offers/`. Payload: `{"offers": [...]}`.
  - Fields confirmed live on 15/12: `id`, `title`, `careers_url`, `careers_apply_url`, `location`, `city`, `country_code`, `remote`, `hybrid`, `description`, `requirements`, `published_at` (format `"2026-12-10 13:24:56 UTC"`), `company_name`.
  - Keep an offer when `remote` is true, `country_code == "BR"`, or `location` has a LATAM marker.
  - `work_mode`: `"remoto"` if remote, `"hibrido"` if hybrid, else `location`.
  - `description` is the description joined with the requirements.
  - `region = "brasil"` when `country_code == "BR"`. `external_id = f"{slug}:{id}"`.
- Fixtures use made-up companies and jobs. Each fixture has one Brazilian job, one remote job and one non-LATAM on-site job.

- [ ] **Step 1: Write failing tests.**
  - `parse_board` on each fixture returns 2 kept jobs and a total of 3, with the right `external_id`, `region`, `work_mode` and `published_at`.
  - `fetch` through a `MockTransport` calls the exact URLs: the Workable URL with `details=true`, and `https://acme.recruitee.com/api/offers/`.
  - `get_board_source_classes()` keys equal `set(ATS_NAMES)`.
  - Both sources appear in `get_registered_sources()`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_workable_recruitee.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "feat: fontes Workable e Recruitee via API pública"`

### Task 6: Detalhes por fonte e coleta de teste

**Files:**
- Modify: `app/models.py` (`ScrapeRun.source_details_json: str = "{}"`), `app/db.py` (ALTER `scrape_run ADD COLUMN source_details_json TEXT NOT NULL DEFAULT '{}'`), `app/services/scraper_service.py`, `app/daos/scrape_run_dao.py`
- Test: `tests/test_phase8_detalhes_fonte.py`

**Interfaces:**
- Consumes: `BoardSource.board_results` (Task 4).
- Produces:
  - `ScrapeReport.source_details: Dict[str, Dict[str, object]]`, with per-source keys `fetched`, `new`, `updated`, `closed` (ints), `error` (str, `""` when none) and `robots_blocked` (int);
  - `run_collection(session, source_names=None, sources_override=None)`, with the signature unchanged;
  - `run_collection_tracked(session, trigger, sources_override=None, source_names: Optional[List[str]] = None) -> Optional[ScrapeReport]`;
  - `scrape_run_dao.finish_run` also writes `source_details_json`;
  - `scrape_run_dao.get_last_finished_run(session, include_tests: bool = False)`, which excludes `trigger == "teste"` unless `include_tests`;
  - `scrape_run_dao.get_latest_source_details(session) -> Dict[str, Dict[str, object]]`. For each source, it returns the details from the newest finished run of any trigger that has it, plus `"finished_at"` (datetime). It scans at most the 50 newest runs.

**`robots_blocked` value:**

| Source kind | Value |
|---|---|
| `BoardSource` | Count of boards with status `robots` |
| Source that raised `RobotsDisallowed` | 1 |
| Source whose `last_error` contains `"robots.txt"` | 1 |
| Anything else | 0 |

The per-source `except` must keep its `session.rollback()`.

- [ ] **Step 1: Write failing tests.** Reuse the `_FakeSource` and `_ExplodingSource` pattern from `tests/test_phase7_coleta.py`.
  - A run with a fake github source (3 jobs) gives `report.source_details["github"] == {"fetched": 3, "new": 3, "updated": 0, "closed": 0, "error": "", "robots_blocked": 0}`.
  - An exploding source has `error == "boom"`.
  - A source whose `fetch` raises `RobotsDisallowed("https://x/y")` gives `robots_blocked == 1` and an error containing `"robots.txt"`.
  - `run_collection_tracked(session, "teste", sources_override=[...])` writes a run with `trigger == "teste"`. After it:
    - `get_last_finished_run(session)` is `None`, and `describe_last_collection` returns `"Nenhuma coleta ainda"`;
    - `get_last_finished_run(session, include_tests=True)` returns it.
  - `get_latest_source_details`: an older full run with github (fetched 1) and ciee (fetched 2), then a newer "teste" run with github (fetched 5), gives github 5 and ciee 2.
  - `run_collection(session, source_names=["github"])` with registry sources monkeypatched passes `["github"]` through to `get_enabled_sources`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_detalhes_fonte.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS, phase 7 collection tests included.
- [ ] **Step 5: Commit:** `git commit -m "feat: detalhes por fonte em cada coleta e coleta de teste fora da última coleta"`

### Task 7: Tela Fontes

**Files:**
- Create: `app/services/sources_service.py`, `app/controllers/sources_controller.py`, `app/templates/sources.html`, `app/templates/partials/source_row.html`, `app/templates/partials/board_row.html`
- Modify: `app/main.py` (register `sources_controller`), `app/templates/base.html` (nav item `Fontes`, `active_nav == 'sources'`, placed before `Uso`), `app/daos/job_dao.py` (`count_open_by_source(session) -> Dict[str, int]`, one `GROUP BY` query)
- Test: `tests/test_phase8_tela_fontes.py`

**Interfaces:**
- Consumes: `get_registered_sources`, `get_latest_source_details`, `run_collection_tracked(..., source_names=)` (Task 6), `company_board_dao` (Task 3).
- Produces:
  - `sources_service.list_source_rows(session) -> List[Dict[str, object]]`. Keys: `name`, `label`, `status_label`, `open_jobs`, `fetched`, `new`, `updated`, `closed`, `error`, `finished_at`, `slow_hint`.
  - `sources_service.source_row(session, name: str) -> Optional[Dict[str, object]]`.
  - `sources_service.list_board_groups(session) -> List[Tuple[str, List[CompanyBoard]]]`, in `ATS_NAMES` order.
  - Routes:

    | Method and path | Behavior |
    |---|---|
    | `GET /sources` | Renders the screen |
    | `POST /sources/{name}/test` | Returns the `source_row.html` partial. 404 for an unknown name. When `run_collection_tracked` returns `None`, the partial shows `Coleta em andamento, tente depois` |
    | `POST /sources/boards/{board_id}/toggle` | Returns `board_row.html` |
    | `POST /sources/boards/{board_id}/delete` | 200 with an empty body (HTMX removes the row). 400 with `Empresas padrão só podem ser desligadas` for a `padrao` board |

**`status_label` rules:**

| Condition | Label |
|---|---|
| `not is_configured()` | `não configurada` |
| No details yet | `sem coleta ainda` |
| `error` contains `robots.txt` and `fetched == 0` | `bloqueada pelo robots.txt` |
| `error` set | `erro` |
| Otherwise | `ok` |

`slow_hint` is `"pode levar ~1 min"` for `gupy`, else `""`.

**Screen layout:**
- Section 1: the table of source rows. Each row has a `Testar` button with `hx-post`, `hx-target` its row, `hx-swap="outerHTML"`, `hx-indicator` and `hx-disabled-elt`.
- Section 2: boards grouped by ATS. Each row shows slug, status, `last_kept/last_total` and the last check, with a toggle button. The `Remover` button appears only for `usuario` boards.
- Section 3: a placeholder `<div id="company-test">`, which Task 8 fills.

- [ ] **Step 1: Write failing tests.** Use the `client` fixture, and monkeypatch `scraper_service.get_enabled_sources` to a fake source in route tests.
  - `GET /sources`:
    - 200;
    - contains `Fontes`, the label of every registered source, and `btgpactual`;
    - the nav link `href="/sources"` is present.
  - `POST /sources/github/test` with a fake 3-job github returns 200 and a row showing `3`. Afterwards, `describe_last_collection` is still `"Nenhuma coleta ainda"`.
  - With `scraper_service._collection_lock` held, the same POST returns 200 containing `Coleta em andamento, tente depois`.
  - `POST /sources/nope/test` returns 404.
  - Toggle flips `enabled`, and the row shows the new state.
  - Delete on a `padrao` board returns 400 with the exact message. Delete on a `usuario` board returns 200, and the row is gone from the DB.
  - `count_open_by_source` counts only `status == "aberta"`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_tela_fontes.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Follow the Tailwind patterns of `usage.html` and `profile.html`.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "feat: tela Fontes com resultado por fonte, empresas e botão Testar"`

### Task 8: Testar empresa

**Files:**
- Create: `app/services/company_probe_service.py`, `app/templates/partials/company_probe.html`
- Modify: `app/controllers/sources_controller.py`, `app/templates/sources.html` (form in `#company-test`)
- Test: `tests/test_phase8_testar_empresa.py`

**Interfaces:**
- Consumes: `get_board_source_classes()` (Task 5), `company_board_dao.add_board` and `list_boards` (Task 3), `http_get_with_retry` and `RobotsDisallowed` (Task 1).
- Produces:
  - `slug_candidates(name: str) -> List[str]`:
    1. Strip accents (NFKD), lowercase, `words = re.findall(r"[a-z0-9]+", s)`.
    2. Candidates are `"".join(words)`, then `"-".join(words)` when there is more than one word.
    3. Dedupe, keep at most 2. No words gives `[]`.
  - `@dataclass ProbeResult(ats: str, slug: str, status: str, total: int = 0, kept: int = 0, sample_titles: List[str] = field(default_factory=list), already_registered: bool = False, error: str = "")`. `status` is one of `encontrada`, `nao_encontrada`, `robots`, `limitado`, `erro`.
  - `probe_company(session, name: str, client: Optional[httpx.Client] = None, sleep: Optional[Callable[[float], None]] = None) -> List[ProbeResult]`:
    - For each candidate, and each ATS in `ATS_NAMES`, it calls `http_get_with_retry(client, url, params=..., delay=1.0, max_retries=0)` and `parse_board`.
    - Status mapping: 404 gives `nao_encontrada`; 429 gives `limitado`; `RobotsDisallowed` gives `robots`; any other HTTP error or `ValueError` gives `erro`; otherwise `encontrada`. `sample_titles` holds up to 3 kept titles.
    - Between consecutive API requests it calls `sleep(1.0)`. The default sleep is skipped under `settings.testing`.
    - It writes nothing.
  - Routes:

    | Method and path | Behavior |
    |---|---|
    | `POST /sources/company-test` (form `company`) | Returns `company_probe.html`. An empty or invalid name returns 200 with `Digite o nome de uma empresa` |
    | `POST /sources/boards` (form `ats`, `slug`) | Validates `ats in ATS_NAMES` and `re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", slug)`, else 400. Calls `add_board(..., origin="usuario")` and returns a snippet `Adicionada: {ats}/{slug}. Entra na próxima coleta.` |

  - Result labels in the partial: `Não encontrada`, `Bloqueado pelo robots.txt`, `Limitado pelo site, tente mais tarde`, `erro: …`. A found board shows `{kept} de {total} vagas` plus its titles, and the button `Adicionar`, or `Já cadastrada`.

- [ ] **Step 1: Write failing tests.**
  - `slug_candidates`:
    - `"BTG Pactual"` gives `["btgpactual", "btg-pactual"]`;
    - `"Nubank"` gives `["nubank"]`;
    - `"  Itaú Unibanco "` gives `["itauunibanco", "itau-unibanco"]`;
    - `"C&A Modas"` gives `["camodas", "c-a-modas"]`;
    - `"   "` and `"!!!"` give `[]`.
  - `probe_company(session, "Acme", client=mock, sleep=recorder)` with this `MockTransport`:
    - greenhouse returns 200 with 2 jobs (1 kept);
    - lever returns 404, ashby 429, workable 404;
    - a guard disallows `acme.recruitee.com`.

    Expected: statuses `encontrada`, `nao_encontrada`, `limitado`, `nao_encontrada`, `robots`; the greenhouse result has `total == 2`, `kept == 1` and one sample title; the recorder saw 4 calls of `1.0`; no `Job` rows exist.
  - With `greenhouse/acme` added beforehand, its result has `already_registered is True`.
  - `POST /sources/boards` with `ats=greenhouse, slug=acme` creates a `usuario` row, and repeating it does not duplicate.
  - `ats=foo` gives 400. `slug=../x` gives 400.
  - `POST /sources/company-test` with `company=""` returns 200 with `Digite o nome de uma empresa`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_testar_empresa.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The route creates its own client with `create_http_client()` and closes it.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "feat: testar empresa nos cinco sistemas e adicionar à coleta"`

### Task 9: Encerramento seguro, documentação e verificação ao vivo

**Files:**
- Modify: `app/main.py` (lifespan: after the scheduler shutdown, `get_engine().dispose()` inside try/except), `README.md`, `PROGRESSO.md`
- Test: `tests/test_phase8_encerramento.py`

**Interfaces:**
- Consumes: everything above.
- Produces: docs and the live check report.

**Docs:**
- **README.md:**
  - Drop the SmartRecruiters and Remotive lines. Add Workable and Recruitee.
  - New section "Fontes e robots.txt": the guard rules in 4–6 lines, the Fontes screen, and "Testar empresa".
  - Warning, verbatim: `Não abra data/findmyjob.db com outro programa enquanto o app estiver rodando; use a tela Fontes, ou pare o container antes.`
- **PROGRESSO.md:**
  - "Fase 8 — Fontes com trava de robots.txt" entry.
  - In the source registry: SmartRecruiters and Remotive move to discarded (reason: `robots.txt`), and Workable and Recruitee are added under active.

- [ ] **Step 1: Write a failing test.** Monkeypatch the engine's `dispose` with a recorder. Entering and exiting `TestClient(create_app())` calls it at least once.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_phase8_encerramento.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the lifespan change and the docs.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Live check** against a scratch DB only, never `./data`:
  1. Run `DATA_DIR=<scratch>/live DATABASE_URL=sqlite:///<scratch>/live/findmyjob.db GEMINI_API_KEY= .venv/bin/uvicorn app.main:app --port 8010` in the background.
  2. Wait until `GET /usage/header-widget` shows `Última coleta`. The startup collection runs because the DB is empty. Read results only over HTTP.
  3. `GET /sources`: every source row has numbers. There are no `bloqueada pelo robots.txt` rows, because the sources that remain are allowed.
  4. `POST /sources/company-test company=Nubank`: Ashby shows `encontrada`.
  5. Probe one real Workable account to confirm the payload shape. Try up to 3 well-known companies that publish on `apply.workable.com`. If it is throttled (429), report that instead of retrying. If the shape differs from Task 5, fix the parser and fixture with a test, and commit `fix: ...`.
  6. Stop uvicorn by its PID. Delete `<scratch>/live`.
  7. Record the per-source numbers and the Nubank result in the report.
- [ ] **Step 6: Commit:** `git commit -m "docs: registra a fase 8 e o aviso sobre o banco em uso"`
