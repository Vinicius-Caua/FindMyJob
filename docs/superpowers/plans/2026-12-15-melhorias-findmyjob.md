# Melhorias do FindMyJob: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O perfil passa a aceitar uma faixa de nível. O app traz mais vagas brasileiras, com nível bem detectado, coleta sozinho e mostra o que é novo. Duas ações de IA por vaga, mensagem ao recrutador e preparação de entrevista, usam um contexto de carreira resumido uma única vez.

**Architecture:** Segue as camadas atuais (`controllers/` → `services/` → `daos/`), migrações idempotentes em `app/db.py::init_db`, prompts versionados em `app/prompts/` e IA só pela interface `LLMClient`. O código de carreira fica num serviço novo, `app/services/career_service.py`; o registro de coletas, num DAO novo, `app/daos/scrape_run_dao.py`. Nenhuma dependência nova em `requirements.txt` (decisão do plano).

**Tech Stack:** Python, FastAPI, SQLModel/SQLite (WAL + FTS5), Jinja2 + HTMX, APScheduler, httpx, google-genai, pytest.

**Spec:** `docs/superpowers/specs/2026-12-15-melhorias-findmyjob-design.md`. Leia junto com este plano.

## Global Constraints

- Só o plano gratuito do Gemini, sem billing. Toda chamada passa por `usage_service.check_daily_quota` e é registrada com `llm_dao.log_llm_call`. Os limites atuais (`LLM_DAILY_CALL_LIMIT` 30 e `LLM_DAILY_TOKEN_LIMIT` 250000) não mudam.
- O contexto de carreira **não** entra em `analyze_job`. A análise normal não pode gastar mais cota.
- Nada de dados de contato no Gemini: todo texto do usuário passa por `profile_service.sanitize_pii(text, profile)` antes de ir para um prompt.
- Bancos existentes continuam abrindo. Toda coluna nova entra por `ALTER TABLE ... ADD COLUMN` idempotente em `init_db`, no mesmo estilo de `is_favorite`. Tabelas novas entram por `create_all`.
- Ritmo nos sites: pelo menos 1 s entre requisições à Gupy, e as outras fontes mantêm os limites próprios.
- Os testes das fases 1 a 6 continuam passando. Os testes novos ficam em `tests/test_phase7_*.py`, usando as fixtures de `tests/conftest.py` e um `LLMClient` falso, como `_FakeLLMClient` em `tests/test_phase3_analysis_llm.py`.
- Datas sempre em UTC sem fuso, via `app.models.utc_now()`, como o resto do banco.
- Commits no formato `prefixo: descrição`, em português e numa linha (`feat:`, `fix:`, `refact:`, `docs:`, `test:`), **sem** `Co-Authored-By`. Commit por task só dentro da worktree; o merge na `main` só acontece com aprovação do Vinicius.

## Review Focus

1. **Banco antigo do PC dela abre e migra sem perder perfil, CV e vagas.** Testado nas Tasks 1, 2, 5 e 6, com tabelas no schema antigo criadas à mão antes de `init_db`.
2. **Página da Gupy sem `__NEXT_DATA__` (bloqueio ou desafio) no meio da coleta.** O termo atual para, os outros termos continuam e a coleta não quebra. Testado na Task 3.
3. **Coleta ao subir rodando enquanto alguém clica em "Atualizar".** A segunda é recusada com aviso, sem duas linhas `scrape_run` abertas. Testado na Task 4.
4. **Navegar entre vagas, ou voltar para a lista, dentro de 30 minutos não zera as "novas".** Testado na Task 5.
5. **Contexto de carreira vazio, só com espaços ou maior que 15.000 caracteres.** Vazio esconde as ações; acima do limite, o texto é cortado em 15.000. Testado na Task 6.

---

### Task 1: Faixa de nível no perfil

**Files:**
- Modify: `app/models.py` (`Profile`), `app/db.py` (`init_db`), `app/services/profile_service.py`, `app/controllers/profile_controller.py`, `app/templates/profile.html`, `app/services/scoring_service.py`, `app/controllers/job_controller.py` (`_build_linkedin_search_url`)
- Test: `tests/test_phase7_faixa_nivel.py`

**Interfaces:**
- Produces:
  - `Profile.seniority_min: str = ""` e `Profile.seniority_max: str = ""`;
  - `profile_service.get_seniority_range(profile: Profile) -> tuple[str, str]`: devolve `(min, max)` normalizado, caindo para `(seniority, seniority)` se estiverem vazios, ou `("transicao_de_carreira", "junior")` quando `seniority == "transicao_de_carreira"`;
  - `scoring_service.SENIORITY_RANK` sem mudanças.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_migration_backfills_range_from_legacy_seniority(tmp_path):
    # cria test.db com a tabela profile do schema antigo (sem seniority_min/max),
    # insere id=1 com seniority='transicao_de_carreira', roda init_db(engine)
    assert (row.seniority_min, row.seniority_max) == ("transicao_de_carreira", "junior")
    # repete com seniority='pleno' -> ("pleno", "pleno")

def test_profile_form_saves_range_and_swaps_inverted(client, db_session):
    client.post("/profile", data={"seniority_min": "pleno", "seniority_max": "junior", ...})
    p = profile_dao.get_or_create_profile(db_session)
    assert (p.seniority_min, p.seniority_max) == ("junior", "pleno")

def test_score_range_deltas(db_session):
    # perfil junior..pleno, sem tags; vagas idênticas, só muda o seniority
    # delta = score(vaga_nivel) - score(vaga 'nao_informado')
    assert delta("junior") == 15 and delta("pleno") == 15
    assert delta("estagio") == 8
    assert delta("senior") == -15
    # perfil estagio..junior: delta("senior") == -35, delta("pleno") == -15

def test_compact_profile_shows_range():
    assert "Seniority: junior a pleno" in profile_service.build_compact_profile(p)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_faixa_nivel.py -v`
Expected: FAIL (o atributo `seniority_min` não existe)

- [ ] **Step 3: Implementar**
  - Adicionar os dois campos ao `Profile`.
  - Em `init_db`: `ALTER TABLE profile ADD COLUMN seniority_min TEXT NOT NULL DEFAULT ''` e o mesmo para `seniority_max`. Na mesma passagem, fazer o backfill das linhas com faixa vazia pela regra de `get_seniority_range`.
  - `update_profile_from_form`: ler `seniority_min` e `seniority_max` dos valores válidos (`estagio`, `junior`, `pleno`, `senior`, `transicao_de_carreira`), trocar os dois se o mínimo vier acima do máximo e gravar `seniority = seniority_min` para manter compatibilidade.
  - `profile_controller.update_profile`: repassar os dois campos.
  - `profile.html`: dois selects, "Nível de" e "até", no lugar do atual, usando `seniority_options`.
  - `score_job`: trocar o bloco de nível pela regra da faixa (spec 7.1): dentro da faixa `+seniority_exact`, abaixo do mínimo `+seniority_adjacent_entry`, 1 acima do máximo `−seniority_one_above_penalty` e 2 ou mais acima `−seniority_two_plus_above_penalty`.
  - `build_compact_profile`: escrever `Seniority: {min} a {max}`, ou só `{min}` quando forem iguais.
  - `_build_linkedin_search_url`: usar o mínimo da faixa.

- [ ] **Step 4: Rodar os testes novos e os antigos**

Run: `pytest -q`
Expected: tudo PASS. Testes antigos que mandam só `seniority` continuam valendo, porque o form sem `seniority_min` cai no `seniority` legado. Se algum teste antigo checar `Seniority: junior` no perfil compacto, ele continua passando quando min = max.

- [ ] **Step 5: Commit**

```bash
git add app/ tests/test_phase7_faixa_nivel.py
git commit -m "feat: perfil aceita faixa de nível e a nota considera a faixa"
```

### Task 2: Detecção de nível, dica da fonte e reclassificação

**Files:**
- Modify: `app/scrapers/base.py` (`detect_seniority`, `normalize_raw_job`), `app/models.py` (`Job`), `app/daos/job_dao.py` (`upsert_job`), `app/services/scraper_service.py` (`run_collection`, `reclassify_all_seniority`), `app/db.py` (`init_db`)
- Test: `tests/test_phase7_deteccao_nivel.py`

**Interfaces:**
- Consumes: `scoring_service.rescore_all_jobs(session) -> int`
- Produces:
  - `Job.seniority_hint: str = ""`;
  - `detect_seniority(raw_sen: str = "", title: str = "", text: str = "") -> str`, com a mesma assinatura e as regras novas;
  - `scraper_service.reclassify_all_seniority(session: Session) -> int`: recalcula o nível de todas as vagas e devolve quantas mudaram.

- [ ] **Step 1: Escrever os testes que falham**

```python
@pytest.mark.parametrize("hint,title,body,expected", [
    ("", "Desenvolvedor Backend Jr", "", "junior"),
    ("", "Jr. Developer", "", "junior"),
    ("", "Software Engineer I", "", "junior"),
    ("", "Software Engineer II", "", "pleno"),
    ("", "Software Engineer III", "", "senior"),
    ("", "Associate Software Engineer", "", "junior"),
    ("", "Jovem Aprendiz TI", "", "estagio"),
    ("", "Suporte de TI", "", "nao_informado"),
    ("", "Desenvolvedor Python", "You will be leading initiatives", "nao_informado"),
    ("", "Analista de Dados", "especialista em atendimento ao cliente", "nao_informado"),
    ("", "Analista de Dados", "Buscamos pessoa para vaga júnior", "junior"),
    ("", "Backend Developer", "3+ years of experience with Python", "pleno"),
    ("", "Backend Developer", "1 ano de experiência", "junior"),
    ("", "Desenvolvedor", "5 anos de experiência em Java", "senior"),
    ("Mid-Level", "Engineer", "", "pleno"),
    ("", "Engenheiro de Dados Especialista", "", "senior"),
])
def test_detect_seniority(hint, title, body, expected): ...

def test_upsert_recomputes_wrong_seniority(db_session):
    # vaga salva como 'senior' (falso), coletada de novo com hint 'junior' -> 'junior'

def test_normalize_keeps_source_hint():
    assert normalize_raw_job(RawJob(..., seniority="Entry level")).seniority_hint == "Entry level"

def test_migration_reclassifies_all_jobs_once(tmp_path):
    # tabela job no schema antigo (sem seniority_hint), uma vaga 'senior' cujo título é "Desenvolvedor Jr"
    # e uma 'nao_informado' cujo título é "Software Engineer II"; roda init_db
    # -> 'junior' e 'pleno', com local_score recalculado
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_deteccao_nivel.py -v`
Expected: FAIL nos casos novos

- [ ] **Step 3: Implementar**
  - **`detect_seniority`:** mantém as listas atuais de palavras, mais as palavras novas da spec 7.2, todas casadas com limite de palavra (`\b`), e na mesma ordem de hoje (estágio, júnior, pleno, sênior).
    - As palavras valem em `raw_sen` e no título.
    - "I", "II" e "III" só contam como último token do título.
    - No corpo (primeiros 1.500 caracteres), só valem duas regras:
      - expressão explícita: `\b(vaga|n[ií]vel|posi[cç][aã]o|cargo)\s+(de\s+)?(est[aá]gio|j[uú]nior|pleno|s[eê]nior)\b` ou `\b(for an?|as an?|seeking an?|looking for an?)\s+(junior|mid-level|senior)\b`;
      - anos de experiência, se nada acima casou: `(\d{1,2})\s*\+?\s*(anos?|years?)\s+(de\s+|of\s+)?(experi[eê]ncia|experience)`. 0 a 1 ano é júnior, 2 a 4 é pleno, 5 ou mais é sênior, e vale o primeiro número encontrado.
  - **`normalize_raw_job`:** `seniority_hint = (raw.seniority or "").strip()[:60]`.
  - **`upsert_job`:** depois de juntar descrição e dica (`existing.seniority_hint = candidate.seniority_hint or existing.seniority_hint`), recalcular `existing.seniority = detect_seniority(existing.seniority_hint, existing.title, existing.description)` sempre, no lugar da regra que só preenchia "nao_informado".
  - **`run_collection`:** quando o job devolvido pelo upsert tiver `seniority` diferente do candidato, chamar `apply_score` nele de novo e salvar, porque a nota foi calculada com o nível do candidato.
  - **`init_db`:** adicionar a coluna `seniority_hint TEXT NOT NULL DEFAULT ''`. **Só quando a coluna acabou de ser criada**, depois do bloco de migração, abrir um `Session(target)` e chamar `reclassify_all_seniority` e depois `rescore_all_jobs`, com import dentro da função para evitar import circular.

- [ ] **Step 4: Rodar tudo**

Run: `pytest -q`
Expected: tudo PASS

- [ ] **Step 5: Medir a meta numa cópia do banco real** (alvo, não bloqueio; spec 7.2)

Run:

```bash
T=$(mktemp -d)
sqlite3 /home/viniciuscaua/Documentos/Programacao/Projetos/FindMyJob/data/findmyjob.db ".backup $T/medida.db"
python -c "import sys; from app.db import create_sqlite_engine, init_db; init_db(create_sqlite_engine('sqlite:///'+sys.argv[1]))" "$T/medida.db"
sqlite3 "$T/medida.db" "select round(100.0*sum(seniority='nao_informado')/count(*),1) from job;"
```

Expected: um número; o alvo é abaixo de 25 (antes era 43,2). Informe o número no relatório da task. Se passar de 25, **não** crie regras novas: informe e siga. O banco real só é lido pelo `.backup`; nunca rode `init_db` nele.

- [ ] **Step 6: Commit**

```bash
git add app/ tests/test_phase7_deteccao_nivel.py
git commit -m "feat: detecção de nível por palavra inteira, anos de experiência e dica da fonte"
```

### Task 3: Mais buscas na Gupy, a partir da faixa

**Files:**
- Modify: `app/config.py` (`Settings`), `app/scrapers/gupy.py`, `app/services/scraper_service.py` (`derive_queries`)
- Test: `tests/test_phase7_gupy.py`

**Interfaces:**
- Consumes: `profile_service.get_seniority_range` (Task 1)
- Produces:
  - `Settings.gupy_max_queries: int = 8`, `Settings.gupy_max_pages: int = 5` e `Settings.gupy_delay_seconds: float = 1.0`;
  - `GupySource(max_pages: Optional[int] = None, max_queries: Optional[int] = None)`: quando os argumentos vêm `None`, usa as Settings.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_derive_queries_uses_8_tags_and_one_base_per_level():
    # 10 tags, faixa junior..pleno
    assert derive_queries(p) == tags[:8] + ["desenvolvedor júnior", "desenvolvedor pleno"]

def test_gupy_fetch_respects_limits_and_delay(monkeypatch):
    # http_get_with_retry falso: grava (url, delay) e devolve sempre 12 vagas com total=999
    jobs = GupySource().fetch([f"t{i}" for i in range(10)], client=SimpleNamespace())
    assert len(calls) == 8 * 5
    assert all(d == 1.0 for _, d in calls)

def test_gupy_blocked_page_stops_term_and_continues(monkeypatch):
    # página 2 do termo "a" devolve HTML sem __NEXT_DATA__ -> o termo "a" para; "b" continua
    assert urls_pedidas == ["a p1", "a p2", "b p1", ...]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_gupy.py -v`
Expected: FAIL (3 termos e 2 páginas hoje)

- [ ] **Step 3: Implementar**
  - `derive_queries`: `tags[:8]` mais um termo-base para cada nível entre o mínimo e o máximo da faixa, usando o `seniority_map` atual e sem duplicar.
  - `GupySource`: ler os padrões das Settings e passar `delay=settings.gupy_delay_seconds` para `http_get_with_retry`.
  - Uma página sem `__NEXT_DATA__` devolve `([], 0)` e cai no `break` que já existe. O teste garante que o próximo termo continua.

- [ ] **Step 4: Rodar tudo**

Run: `pytest -q`
Expected: tudo PASS

- [ ] **Step 5: Commit**

```bash
git add app/ tests/test_phase7_gupy.py
git commit -m "feat: gupy busca até 8 termos e 5 páginas com pausa de 1 s"
```

### Task 4: Registro de coletas, coleta ao subir e "última coleta"

**Files:**
- Create: `app/daos/scrape_run_dao.py`
- Modify: `app/models.py` (`ScrapeRun`), `app/services/scraper_service.py`, `app/services/scheduler_service.py`, `app/controllers/job_controller.py` (`refresh_jobs`), `app/controllers/usage_controller.py` (`header_quota_widget`), `app/templates/partials/header_quota.html`, `app/templates/partials/jobs_list.html`, `README.md`
- Test: `tests/test_phase7_coleta.py`

**Interfaces:**
- Produces:
  - `ScrapeRun(id, started_at, finished_at: Optional[datetime], trigger: str, new_jobs: int = 0, updated_jobs: int = 0, closed_jobs: int = 0, errors_json: str = "{}")`, tabela `scrape_run`;
  - `scrape_run_dao.start_run(session, trigger: str) -> ScrapeRun`;
  - `scrape_run_dao.finish_run(session, run: ScrapeRun, report: ScrapeReport) -> ScrapeRun`;
  - `scrape_run_dao.get_last_finished_run(session) -> Optional[ScrapeRun]`;
  - `scraper_service.run_collection_tracked(session, trigger: str, sources_override=None) -> Optional[ScrapeReport]`: devolve `None` se já houver coleta rodando. Usa um `threading.Lock` do módulo com `acquire(blocking=False)`;
  - `scraper_service.is_collection_running() -> bool`;
  - `scraper_service.describe_last_collection(session, now: Optional[datetime] = None) -> str`;
  - `scheduler_service.needs_catch_up(last_finished_at: Optional[datetime], now: datetime, interval_hours: int) -> bool`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_needs_catch_up():
    now = utc_now()
    assert needs_catch_up(None, now, 6) is True
    assert needs_catch_up(now - timedelta(hours=7), now, 6) is True
    assert needs_catch_up(now - timedelta(hours=2), now, 6) is False

def test_tracked_run_records_row(db_session):
    rep = run_collection_tracked(db_session, "manual", sources_override=[FakeSource(2 vagas)])
    run = get_last_finished_run(db_session)
    assert run.trigger == "manual" and run.new_jobs == 2 and run.finished_at is not None

def test_second_collection_refused_while_running(db_session):
    scraper_service._collection_lock.acquire()
    try:
        assert run_collection_tracked(db_session, "manual", sources_override=[]) is None
    finally:
        scraper_service._collection_lock.release()
    assert scrape_run_count(db_session) == 0

def test_describe_last_collection_labels(db_session):
    assert describe_last_collection(db_session) == "Nenhuma coleta ainda"
    # run concluída há 2 h -> "Última coleta: há 2 h"; há 25 min -> "Última coleta: há 25 min"
    # lock tomado -> "Coletando agora…"

def test_refresh_shows_busy_message(client):
    # lock tomado; POST /jobs/refresh com HX-Request -> resposta contém "Já existe uma coleta em andamento"

def test_header_widget_shows_last_collection(client, db_session):
    # run concluída há 2 h -> GET /usage/header-widget contém "Última coleta: há 2 h"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_coleta.py -v`
Expected: FAIL (`ScrapeRun` não existe)

- [ ] **Step 3: Implementar**
  - **`run_collection_tracked`:** grava a linha de início, chama `run_collection` e grava o fim no `finally`, guardando `report.errors` em `errors_json`. Se `run_collection` levantar exceção, a linha ainda recebe `finished_at`.
  - **`_scheduled_scrape_job`:** passa a chamar `run_collection_tracked(session, "scheduled")`.
  - **`start_scheduler`:** depois de registrar o job de intervalo, se `needs_catch_up(...)` (lendo a última coleta num `Session` próprio), registrar `add_job(..., next_run_time=datetime.now(tz), id="startup_job_scrape")` com o gatilho `"startup"`.
  - **`refresh_jobs`:** usar o gatilho `"manual"`. Quando vier `None`, colocar `collection_busy=True` no contexto, e `jobs_list.html` mostra "Já existe uma coleta em andamento. Tente de novo em alguns minutos."
  - **Cabeçalho:** o contexto de `header_quota_widget` ganha `last_collection_label`, mostrado ao lado do medidor de cota.
  - **README:** seção "Deixar sempre ligado", com o texto da spec 7.3 (Windows/macOS: "Start Docker Desktop when you sign in"; Linux: `systemctl enable docker`; `docker compose down` só para desligar de propósito) e a nota de Windows da spec, seção 8 (risco de "database is locked" e o plano B pelo WSL2).

- [ ] **Step 4: Rodar tudo**

Run: `pytest -q`
Expected: tudo PASS

- [ ] **Step 5: Commit**

```bash
git add app/ tests/test_phase7_coleta.py README.md
git commit -m "feat: registro de coletas, coleta ao subir e última coleta no cabeçalho"
```

### Task 5: Novas desde a última visita

**Files:**
- Modify: `app/models.py` (`Profile`), `app/db.py`, `app/services/profile_service.py`, `app/daos/job_dao.py` (`search_jobs`), `app/controllers/job_controller.py` (`list_jobs`, `_query_context`), `app/templates/jobs.html`, `app/templates/partials/jobs_list.html`
- Test: `tests/test_phase7_novas.py`

**Interfaces:**
- Produces:
  - `Profile.jobs_last_visit_at: Optional[datetime] = None` e `Profile.jobs_previous_visit_at: Optional[datetime] = None`;
  - `profile_service.VISIT_GAP_MINUTES = 30`;
  - `profile_service.register_jobs_visit(session, now: Optional[datetime] = None) -> Profile`;
  - `job_dao.search_jobs(..., only_new: bool = False, new_since: Optional[datetime] = None, ...)`: com `only_new`, corta em `new_since` ou, sem ele, em agora − 24 h;
  - `job_dao.count_new_jobs(session, since: datetime) -> int`, que conta só vagas `aberta`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_register_visit_gap_rule(db_session):
    t0 = utc_now()
    p = register_jobs_visit(db_session, now=t0)
    assert p.jobs_last_visit_at == t0 and p.jobs_previous_visit_at is None
    p = register_jobs_visit(db_session, now=t0 + timedelta(minutes=10))
    assert p.jobs_previous_visit_at is None and p.jobs_last_visit_at == t0 + timedelta(minutes=10)
    p = register_jobs_visit(db_session, now=t0 + timedelta(minutes=50))
    assert p.jobs_previous_visit_at == t0 + timedelta(minutes=10)

def test_only_new_uses_previous_visit(client, db_session):
    # previous_visit = agora − 3 dias; vaga A vista há 2 dias, vaga B há 5 dias
    # GET /jobs?only_new=1 (HX) -> lista contém A e não contém B

def test_full_page_shows_new_count_and_hx_does_not_roll(client, db_session):
    # GET /jobs (página inteira) -> contém "vagas novas desde a sua última visita"
    # GET /jobs com HX-Request -> jobs_last_visit_at inalterado

def test_migration_adds_visit_columns_on_old_profile(tmp_path): ...
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_novas.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar**
  - Colunas e migração (`DATETIME`, aceitando nulo).
  - `register_jobs_visit` pela regra da spec 7.3:
    - sem último acesso: last = agora;
    - com mais de 30 min: previous = last e last = agora;
    - senão: só last = agora.
  - `list_jobs`: chama `register_jobs_visit` **só** na página inteira, sem `HX-Request`, antes de montar o contexto.
  - `_query_context`: passa `new_since=profile.jobs_previous_visit_at`.
  - Templates: o rótulo do filtro passa a ser "Novas desde a última visita". O aviso no topo diz "{n} vagas novas desde a sua última visita", com link para `/jobs?only_new=1`, e só aparece quando n > 0 e existe visita anterior.

- [ ] **Step 4: Rodar tudo**

Run: `pytest -q`
Expected: tudo PASS. Se um teste antigo checar o texto "Só novas (24h)", atualize esse texto no teste.

- [ ] **Step 5: Commit**

```bash
git add app/ tests/test_phase7_novas.py
git commit -m "feat: filtro e aviso de vagas novas desde a última visita"
```

### Task 6: Campo de contexto de carreira e resumo único

**Files:**
- Create: `app/services/career_service.py`, `app/prompts/career_brief_v1.md`
- Modify: `app/models.py` (`Profile`), `app/db.py`, `app/llm/schemas.py`, `app/services/profile_service.py` (`update_profile_from_form`), `app/controllers/profile_controller.py`, `app/templates/profile.html`
- Test: `tests/test_phase7_contexto_carreira.py`

**Interfaces:**
- Produces:
  - `Profile.career_context: str = ""`, `Profile.career_brief_json: str = ""` e `Profile.career_brief_hash: str = ""`;
  - `career_service.CAREER_CONTEXT_MAX_CHARS = 15000` e `career_service.BRIEF_PROMPT_VERSION = "v1"`;
  - `career_service.context_hash(text: str) -> str`: `sha256` dos primeiros 16 caracteres hexadecimais do texto já sem espaços nas pontas;
  - `career_service.has_career_context(profile: Profile) -> bool`;
  - `@dataclass CareerBriefOutcome(brief: Optional[CareerBriefSchema] = None, cache_hit: bool = False, limit_reached: bool = False, needs_api_key: bool = False, error_message: str = "")`;
  - `career_service.ensure_career_brief(session, llm_client: Optional[LLMClient] = None) -> CareerBriefOutcome`;
  - schemas `StarStory(titulo, situacao, tarefa, acao, resultado: str)` e `CareerBriefSchema(destaques: List[str] (max 8), stack: List[str] (max 20), historias: List[StarStory] (max 6), pontos_fortes: List[str] (max 5))`.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_context_saved_truncated_and_brief_reset_on_change(client, db_session):
    client.post("/profile", data={..., "career_context": "x" * 16000})
    p = get_or_create_profile(db_session)
    assert len(p.career_context) == 15000
    # brief_json preenchido à mão + POST com texto diferente -> career_brief_json == "" e hash novo

def test_brief_generated_once_and_cached(db_session):
    fake = FakeLLM(CareerBriefSchema(...))
    ensure_career_brief(db_session, llm_client=fake)
    out = ensure_career_brief(db_session, llm_client=fake)
    assert out.cache_hit and len(fake.prompts) == 1

def test_brief_prompt_has_no_contact_data(db_session):
    # perfil com email/telefone; contexto contendo os dois -> nenhum dos dois aparece em fake.prompts[0]

def test_brief_respects_daily_quota(db_session, monkeypatch):
    # LLM_DAILY_CALL_LIMIT=0 -> limit_reached True e nenhum prompt enviado

def test_whitespace_context_counts_as_empty():
    assert has_career_context(Profile(career_context="   \n ")) is False

def test_all_new_schemas_compile_with_google_genai():
    # mesmo padrão de test_all_llm_schemas_compile_with_google_genai, para CareerBriefSchema

def test_migration_adds_career_columns_on_old_profile(tmp_path):
    # tabela profile no schema antigo com nome e CV; roda init_db
    # -> career_context == "" e os dados antigos continuam lá
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_contexto_carreira.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar**
  - Colunas `TEXT NOT NULL DEFAULT ''` e migração.
  - O form ganha a área de texto `career_context` (`maxlength="15000"`). Logo abaixo, o aviso exato da spec 7.4: "Não cole nomes internos de sistemas, dados de clientes ou de colegas. No plano gratuito, o Google pode usar o que é enviado ao Gemini".
  - `update_profile_from_form` corta em 15.000 caracteres. Se o `context_hash` mudar, limpa `career_brief_json` e grava o hash novo.
  - `ensure_career_brief` segue o fluxo de `analysis_service.analyze_job`:
    1. cache (`career_brief_hash == context_hash` e `career_brief_json` preenchido): registra a chamada com `cache_hit=True`;
    2. senão, `check_daily_quota` e a chave da API;
    3. prompt com `sanitize_pii(career_context, profile)`;
    4. `generate_structured(prompt, CareerBriefSchema)`;
    5. grava o JSON e registra `log_llm_call(call_type="career_brief", ...)`.
  - O prompt `career_brief_v1.md` segue o formato de `analyze_job_v1.md`: cabeçalho de versão, "Reply ONLY with valid JSON", tudo em pt-BR, os limites de cada lista e a instrução de manter números e resultados.

- [ ] **Step 4: Rodar tudo**

Run: `pytest -q`
Expected: tudo PASS

- [ ] **Step 5: Commit**

```bash
git add app/ tests/test_phase7_contexto_carreira.py
git commit -m "feat: contexto de carreira no perfil com resumo gerado uma vez"
```

### Task 7: Mensagem para recrutador e preparação de entrevista

**Files:**
- Create: `app/prompts/recruiter_message_v1.md`, `app/prompts/interview_prep_v1.md`, `app/templates/partials/career_recruiter_message.html`, `app/templates/partials/career_interview_prep.html`
- Modify: `app/models.py` (`CareerOutput`), `app/llm/schemas.py`, `app/services/career_service.py`, `app/services/tailor_service.py` (`_detect_job_language` vira `detect_job_language`, pública, e a chamada atual é atualizada), `app/controllers/job_controller.py`, `app/templates/job_detail.html`
- Test: `tests/test_phase7_acoes_carreira.py`

**Interfaces:**
- Consumes: `ensure_career_brief`, `has_career_context` e `context_hash` (Task 6); `llm_dao.get_latest_analysis_for_job(session, job_id)`.
- Produces:
  - `CareerOutput(id, job_id, kind: str, brief_hash: str, analysis_id: int, prompt_version: str, result_json: str, input_tokens: int = 0, output_tokens: int = 0, created_at)`, tabela `career_output`. `kind` vale `"recruiter_message"` ou `"interview_prep"`;
  - schemas:
    - `RecruiterMessageSchema(assunto: str, mensagem: str)`;
    - `InterviewQuestion(pergunta, historia, roteiro: str)`;
    - `GapTalk(lacuna, como_falar: str)`;
    - `InterviewPrepSchema(perguntas: List[InterviewQuestion] (min 6, max 8), lacunas: List[GapTalk] (max 5), perguntas_para_empresa: List[str] (min 3, max 3))`;
  - `@dataclass CareerActionOutcome(result: Optional[BaseModel] = None, cache_hit: bool = False, limit_reached: bool = False, needs_api_key: bool = False, error_message: str = "")`;
  - `career_service.generate_recruiter_message(session, job_id: int, llm_client=None) -> CareerActionOutcome` e `career_service.generate_interview_prep(session, job_id: int, llm_client=None) -> CareerActionOutcome`;
  - `career_service.career_actions_available(session, job_id: int) -> bool`: verdadeiro quando há contexto **e** análise da vaga;
  - rotas `POST /jobs/{job_id}/recruiter-message` e `POST /jobs/{job_id}/interview-prep`, que devolvem os partials.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_actions_hidden_without_context_or_analysis(client, db_session):
    # sem contexto -> job_detail não contém "Mensagem para recrutador"
    # com contexto e sem análise -> também não contém
    # com contexto e análise -> contém "Mensagem para recrutador" e "Preparar entrevista"

def test_recruiter_message_uses_brief_and_analysis_not_raw_description(db_session):
    # descrição com o marcador "DESCRICAO_BRUTA_123"; prompt da ação não contém o marcador
    # e contém o JSON do brief e o da análise; um prompt de brief + um da ação no total

def test_recruiter_message_language_follows_job(db_session):
    # vaga "Backend Engineer" com análise em inglês -> o prompt contém "English"

def test_action_cached_by_brief_and_analysis(db_session):
    # 2ª chamada: cache_hit True e nenhum prompt novo; contexto alterado -> chamada nova

def test_action_blocked_by_quota(db_session, monkeypatch):
    # LLM_DAILY_CALL_LIMIT=0 -> limit_reached True; o partial mostra a mesma mensagem de limite da análise

def test_interview_prep_schema_limits():
    # InterviewPrepSchema com 5 perguntas ou 4 perguntas_para_empresa -> ValidationError
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `pytest tests/test_phase7_acoes_carreira.py -v`
Expected: FAIL

- [ ] **Step 3: Implementar**
  - As duas funções seguem o mesmo fluxo:
    1. buscar a análise mais recente; sem ela, `error_message="Analise a vaga primeiro."`;
    2. `ensure_career_brief` (repassar `limit_reached` e `needs_api_key`);
    3. procurar no cache por `(job_id, kind, brief_hash, analysis_id, prompt_version)` e, se achar, registrar com `cache_hit=True`;
    4. `check_daily_quota`;
    5. montar o prompt com o JSON do brief, o `result_json` da análise, título e empresa, e `detect_job_language(job.title, analysis)`;
    6. `generate_structured`, gravar o `CareerOutput` e chamar `log_llm_call` com `call_type` igual ao `kind`.
  - Prompts:
    - Mensagem: "assunto" e "mensagem" de até 120 palavras no idioma da vaga, citando 2 ou 3 destaques que casam com os requisitos atendidos. O serviço não corta o texto: o limite fica no prompt.
    - Entrevista: tudo em pt-BR, de 6 a 8 perguntas, cada uma com a história STAR mais indicada e um roteiro de 2 linhas, as lacunas da análise com como falar delas, e 3 perguntas para a empresa.
  - `job_detail.html`: os dois botões HTMX ficam embaixo da análise, só quando `career_actions_available`. Os resultados aparecem em partials, com botão de copiar na mensagem.

- [ ] **Step 4: Rodar tudo**

Run: `pytest -q`
Expected: tudo PASS

- [ ] **Step 5: Commit**

```bash
git add app/ tests/test_phase7_acoes_carreira.py
git commit -m "feat: mensagem para recrutador e preparação de entrevista por vaga"
```

### Task 8: Verificação final no app de verdade

**Files:** nenhum código novo. Atualizar `PROGRESSO.md` com a "Fase 7" e as decisões.

- [ ] **Step 1:** `pytest -q`. Expected: tudo PASS. Anote o total de testes.
- [ ] **Step 2:** Subir o app da worktree numa **cópia** dos dados, **sem Docker**. Rodar `docker compose up --build` no repositório principal migraria o banco real, que ainda guarda o perfil dela.

```bash
T=$(mktemp -d)
sqlite3 /home/viniciuscaua/Documentos/Programacao/Projetos/FindMyJob/data/findmyjob.db ".backup $T/findmyjob.db"
DATA_DIR=$T DATABASE_URL=sqlite:///$T/findmyjob.db uvicorn app.main:app --port 8010
```

  Em `http://127.0.0.1:8010`, confira:
  - o cabeçalho mostra "Coletando agora…" e depois "Última coleta: há 0 min";
  - o perfil mostra a faixa de nível e o campo de contexto;
  - uma vaga analisada mostra os dois botões novos.

  Expected: as três telas como descritas. As ações de IA só podem ser testadas com `GEMINI_API_KEY` configurada.
- [ ] **Step 3:** Commit:

```bash
git add PROGRESSO.md
git commit -m "docs: registra a fase 7 no progresso"
```

## Depois da implementação (com o Vinicius, fora das tasks)

Estes passos mexem em dados reais e só acontecem com a aprovação dele, nesta ordem:

1. Fazer o merge da branch na `main` local; o push só com pedido dele.
2. Separar os dados dela (spec, seção 8): copiar `data/` para o PC dela, renomear a pasta daqui para `data-backup-<data>/` e subir o container com o código novo.
3. Escrever `contexto-carreira-vinicius.md` na pasta de carreira, com as regras da spec 7.4.
