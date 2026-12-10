# Progresso — FindMyJob

## Status Atual

- **Fase atual:** Fase 6 — Acabamento, Fontes Extras e Verificação Final
- **Estado:** concluída (todas as Fases 0 a 6 finalizadas e verificadas)
- **Última atualização:** 2026-12-10

---

## Checklist Geral das Fases

- [x] **Fase 0 — Plano e Validação de Fontes:** validação ao vivo de APIs, `robots.txt` e Termos de Uso.
- [x] **Fase 1 — Base:** Docker (`127.0.0.1:8000`, volume `./data`), FastAPI (MVC `Controller -> Service -> DAO`), SQLite WAL + FTS5 + triggers, 8 modelos SQLModel, tela de Perfil + upload/extração local de CV (PDF/DOCX -> Markdown editável) + testes (`test_phase1_base.py`).
- [x] **Fase 2 — Coleta Núcleo e Score Local:** plugins `Gupy`, `GitHub Issues`, `CIEE` e `ProgramaThor`, normalização com `region`/`state`/`city`, deduplicação, ciclo de `missed_runs`/`provavelmente_encerrada`, APScheduler, motor de score local (0–100), cadastro manual, atalho LinkedIn e tela `/jobs` com FTS5 e filtros + testes (`test_phase2_scraping_scoring.py`).
- [x] **Fase 3 — Análise com IA:** interface `LLMClient`, `GeminiClient` (`google-genai`, temperatura `0.2`, `response_schema`, retry 3x 429/5xx, `models.list`), prompts versionados em `app/prompts/`, zero PII enviado para IA, cache por `(job_id, profile_hash, prompt_version)`, `LLM_DAILY_CALL_LIMIT` e `LLM_DAILY_TOKEN_LIMIT`, tabela `llm_call`, organização opcional de CV, medidor transparente de cota/renovação no cabeçalho (`partials/header_quota.html` + `HX-Trigger`) e telas `/jobs/{id}` + `/usage` + testes (`test_phase3_analysis_llm.py`).
- [x] **Fase 4 — CV Adaptado:** prompt `tailor_cv_v1.md` usando apenas JSON da análise (sem descrição bruta), cache por `(job_id, cv_base_hash, analysis_hash)`, reinserção local do cabeçalho, PDF ATS-friendly (WeasyPrint), DOCX ATS-friendly (`python-docx`, sem tabelas/imagens), histórico de versões e downloads + melhoria geral do CV base a partir das tags e vagas favoritadas (`improve_base_cv_v1.md` / `ProfileCVVersion`) + testes (`test_phase4_cv_tailor.py`).
- [x] **Melhorias Pós-Entrega:** correção do upload/edição do CV via HTMX parcial (`partials/profile_cv_panel.html`) preservando dados de contato digitados, `LinkedIn`/`GitHub` explicitamente opcionais, sistema de favoritos (`Gostei`) com aprendizado local de gostos no score e filtro dedicado (`only_favorites`), autocomplete de tags (`TAG_SUGGESTIONS`), editor estruturado de idiomas + proficiência, resumo/análise IA sob demanda apenas por clique no detalhe da vaga e extração local de redes sociais/canais da empresa (`extract_company_channels`).
- [x] **Fase 5 — Candidaturas:** fluxo "Candidatar-se" abrindo link original + confirmação ao voltar vinculando `cv_version_id`, 10 status + linha do tempo `application_event`, Kanban + Tabela, filtros, anotações, data de próxima ação e destaque visual para `enviada` >15 dias sem mudança + testes (`test_phase5_applications.py`).
- [x] **Fase 6 — Fontes Extras e Acabamento:** 10 plugins adicionais (`Greenhouse`, `Lever`, `SmartRecruiters`, `Ashby`, `Adzuna BR`, `JSearch`, `Jobicy`, `Himalayas`, `WeWorkRemotely RSS`, `Remotive`), testes (`test_phase6_extra_sources.py`), `README.md` completo, verificação Docker + `pytest -v` + smoke tests HTTP.

---

## Registro de Fontes Avaliadas (Termos de Uso & `robots.txt`)

### Ativas / Implementadas
- **Fase 2 (núcleo):** `gupy`, `github` (8 repos BR), `ciee` (API JSON pública), `programathor` (ToS sem vedação a coleta + `robots.txt` liberado).
- **Fase 6 (APIs oficiais & RSS):** `greenhouse` (24 empresas BR/Big Tech), `lever` (5 empresas BR/LATAM), `smartrecruiters` (`country=br`), `ashby`, `jobicy`, `himalayas`, `weworkremotely` (RSS).
- **Fase 6 (opcionais via `.env`):** `adzuna` (`ADZUNA_APP_ID` + `ADZUNA_APP_KEY`), `jsearch` (`JSEARCH_RAPIDAPI_KEY` — agrega Google for Jobs cobrindo LinkedIn/Indeed/Glassdoor/InfoJobs/Catho/Vagas.com), `remotive` (`ENABLE_REMOTIVE=true`, desabilitado por padrão).

### Descartadas para Scraping Direto (e Motivo)
- **InfoJobs BR, Catho, BNE, Vagas.com.br:** proíbem coleta automatizada/crawlers/scraping nos Termos de Uso. Substituídas legalmente pelos plugins oficiais `adzuna` e `jsearch`.
- **LinkedIn, Indeed, Glassdoor, Trabalha Brasil, Coodesh, APInfo:** vedação via `robots.txt` e/ou Termos de Uso.
- **Nube, GeekHunter, Trampos.co, Sólides Vagas:** SPA vazio no HTML estático ou dependente de autenticação de estudante.
- **IMAP (leitura de e-mails):** explicitamente fora do escopo atual.

---

## Decisões Técnicas Registradas

- **Modelo Gemini padrão:** `gemini-3.5-flash-lite` (substituto oficial após descontinuação de `gemini-2.5-flash` em dez/2026), configurável via `GEMINI_MODEL` no `.env`. Validação ao vivo pronta em `/usage` ("Validar modelos Flash") e via `python -m app.llm.check_models` assim que `GEMINI_API_KEY` for preenchida.
- **Arquitetura MVC sem camadas vazias:** `app/controllers/` -> `app/services/` -> `app/daos/`.

---

## Próximo Passo (Do Lado do Usuário)

1. Copiar `.env.example` para `.env`.
2. Preencher `GEMINI_API_KEY` (Google AI Studio) e, opcionalmente, `ADZUNA_APP_ID`/`ADZUNA_APP_KEY`, `JSEARCH_RAPIDAPI_KEY` e `GITHUB_TOKEN`.
3. Rodar `docker compose up -d` e validar os modelos em `http://127.0.0.1:8000/usage`.
