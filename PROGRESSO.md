# Progresso — FindMyJob

## Status Atual

- **Fase atual:** Fase 8 — Fontes com trava de robots.txt
- **Estado:** concluída (todas as Fases 0 a 8 finalizadas e verificadas)
- **Última atualização:** 2026-12-15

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
- [x] **Fase 7 — Faixa de nível, coleta em dia e contexto de carreira:** faixa de nível no perfil (`seniority_min`/`seniority_max`, com migração a partir de `seniority`), classificação de nível mais precisa (dica da fonte, título, anos de experiência, cargos de gestão e arquitetura como sênior) com reclassificação única das vagas existentes, Gupy com mais termos e páginas e no mínimo 1 s entre requisições, registro de coletas (`scrape_run`) com coleta ao subir quando a última está velha e rótulo "Última coleta" no cabeçalho, filtro "Novas desde a última visita" (`jobs_last_visit_at`/`jobs_previous_visit_at`), campo "Contexto de carreira" com resumo gerado uma única vez (`career_brief_v1.md`) e as ações "Mensagem para recrutador" e "Preparar entrevista" + testes (`tests/test_phase7_*.py`, suíte com 109 testes passando) + verificação no app real sobre uma cópia do banco.
- [x] **Fase 8 — Fontes com trava de robots.txt:** trava de `robots.txt` em toda requisição de coleta (`app/scrapers/robots.py`, RFC 9309, `Crawl-delay`, redirecionamentos conferidos), SmartRecruiters e Remotive removidas, empresas dos sistemas de recrutamento no banco (`company_board`) com falha isolada por empresa, novas fontes Workable e Recruitee, detalhes por fonte em cada coleta (`source_details_json`), tela **Fontes** com botão Testar e "Testar empresa", banco fechado ao parar o app + testes (`tests/test_phase8_*.py`).
- [x] **Tema escuro:** botão no topo alterna claro e escuro, com a escolha salva no navegador e o tema do sistema na primeira visita. `app/static/dark.css` é gerado por `scripts/tema_escuro.py` a partir das cores usadas nos templates + teste (`tests/test_tema_escuro.py`).

---

## Registro de Fontes Avaliadas (Termos de Uso & `robots.txt`)

### Ativas / Implementadas
- **Fase 2 (núcleo):** `gupy`, `github` (8 repos BR), `ciee` (API JSON pública), `programathor` (ToS sem vedação a coleta + `robots.txt` liberado).
- **Fase 6 (APIs oficiais & RSS):** `greenhouse` (24 empresas BR/Big Tech), `lever` (5 empresas BR/LATAM), `ashby`, `jobicy`, `himalayas`, `weworkremotely` (RSS).
- **Fase 6 (opcionais via `.env`):** `adzuna` (`ADZUNA_APP_ID` + `ADZUNA_APP_KEY`), `jsearch` (`JSEARCH_RAPIDAPI_KEY` — agrega Google for Jobs cobrindo LinkedIn/Indeed/Glassdoor/InfoJobs/Catho/Vagas.com).
- **Fase 8 (APIs públicas de vagas):** `workable` e `recruitee`, começam sem empresas e recebem empresas pela tela Fontes.

### Descartadas para Scraping Direto (e Motivo)
- **InfoJobs BR, Catho, BNE, Vagas.com.br:** proíbem coleta automatizada/crawlers/scraping nos Termos de Uso. Substituídas legalmente pelos plugins oficiais `adzuna` e `jsearch`.
- **LinkedIn, Indeed, Glassdoor, Trabalha Brasil, Coodesh, APInfo:** vedação via `robots.txt` e/ou Termos de Uso.
- **Nube, GeekHunter, Trampos.co, Sólides Vagas:** SPA vazio no HTML estático ou dependente de autenticação de estudante.
- **IMAP (leitura de e-mails):** explicitamente fora do escopo atual.
- **SmartRecruiters e Remotive (fase 8):** `robots.txt`.

---

## Decisões Técnicas Registradas

- **Modelo Gemini padrão:** `gemini-3.5-flash-lite` (substituto oficial após descontinuação de `gemini-2.5-flash` em dez/2026), configurável via `GEMINI_MODEL` no `.env`. Validação ao vivo pronta em `/usage` ("Validar modelos Flash") e via `python -m app.llm.check_models` assim que `GEMINI_API_KEY` for preenchida.
- **Arquitetura MVC sem camadas vazias:** `app/controllers/` -> `app/services/` -> `app/daos/`.

---

## Decisões da Fase 7

- **Faixa de nível:** o perfil passa a ter um nível mínimo e um máximo ("Nível de" e "até"), em vez de um valor único. A migração preenche os dois a partir do `seniority` antigo, e a nota local das vagas usa a faixa.
- **Detecção de nível:** a ordem é palavras de nível no título ou na dica da fonte, depois cargos de gestão e arquitetura, depois numeral romano e, por último, "associate" (sinal fraco, só vale quando nenhuma palavra de nível apareceu). "Mid-Senior level" conta como sênior. Em faixas de anos de experiência ("1-3", "1 a 3") vale o primeiro número, e números acima de 15 são ignorados por serem texto sobre a história da empresa. As vagas que já existiam foram reclassificadas uma vez, na migração. A fatia de "não informado" era de 43,2% antes e chegou a 37,6% depois da regra de gestão. A meta de ficar abaixo de 25% era um alvo, não um bloqueio, e não foi atingida; regras novas só entram com aprovação.
- **Gestão e arquitetura como sênior:** o Vinicius aprovou em 15/12 tratar títulos com gerente, coordenador, head, diretor, arquiteto e equivalentes em inglês como sênior. A regra olha só título e dica, e um nível explícito vence ("Junior Product Manager" continua júnior).
- **Gupy:** os limites viraram configuração (`GUPY_MAX_QUERIES` = 8 e `GUPY_MAX_PAGES` = 5), com 1 s de pausa entre requisições. Os termos-base da faixa entram na lista, e as tags de interesse ocupam o que sobra dos 8 termos. Se a Gupy responder com erro HTTP (403 ou 429 depois das tentativas), as requisições restantes à Gupy param e as vagas já coletadas são mantidas, em vez de perder tudo.
- **Registro de coletas e coleta ao subir:** a tabela `scrape_run` guarda início, fim, gatilho, contagens de novas, atualizadas e encerradas e os erros por fonte. Ao subir, o app coleta sozinho se a última coleta estiver velha ou não existir. O cabeçalho mostra "Coletando agora…" durante a coleta e "Última coleta: há N min" depois.
- **Regra da visita de 30 minutos:** uma visita é abrir `/jobs` como página inteira depois de pelo menos 30 minutos sem abrir. Dentro desse intervalo só o último acesso é atualizado. O filtro "Novas desde a última visita" usa `first_seen_at` estritamente maior que a visita anterior e, sem visita anterior, volta para 24 h.
- **Contexto de carreira e as duas ações:** o texto fica no perfil, com aviso para não colar nomes internos nem dados de clientes. O Gemini resume o texto uma única vez (resumo reaproveitado pelo hash) e só as ações "Mensagem para recrutador" e "Preparar entrevista" o usam, ambas sobre o JSON da análise e apenas em vagas já analisadas. A análise normal não usa o contexto e não gasta cota extra. Todo texto passa por `sanitize_pii` antes de ir ao Gemini, e as chamadas respeitam os limites diários existentes.
- **Windows e WSL2:** no PC dela (Windows, Docker Desktop) a pasta `./data` fica montada do Windows, e o SQLite em modo WAL pode dar "database is locked" ou erro de I/O, risco maior agora que a coleta ao subir grava enquanto ela navega. O `busy_timeout=5000` ajuda. Se o erro aparecer, o plano B, sem mudar código, é clonar o repositório dentro do WSL2 e rodar o compose de lá. Também convém ligar "Start Docker Desktop when you sign in".
- **Verificação no app real (15/12, cópia do banco, sem chave do Gemini):** a coleta ao subir levou cerca de 1 min 30 s e fechou com 427 novas, 2480 atualizadas, 4 encerradas e nenhum erro; o cabeçalho passou de "Coletando agora…" para "Última coleta: há 0 min". O perfil mostra a faixa de nível e o campo de contexto com o aviso, e uma vaga já analisada mostra os dois botões novos.

## Decisões da Fase 8

- **Trava de robots.txt sem chave para desligar:** toda requisição de coleta passa por `http_get_with_retry`, que consulta a trava antes de sair. Não existe configuração de produção que desligue a trava; só os testes trocam a trava por outra.
- **Empresas no banco:** cada PC tem a própria lista de empresas (`company_board`). A semente padrão nunca religa uma empresa que a pessoa desligou, e empresas padrão só podem ser desligadas, não removidas.
- **"Testar empresa":** no máximo 2 variações do nome × 5 sistemas, sem novas tentativas e com 1 s entre pedidos. Não salva vagas. Uma conta que existe sem vagas aparece como "0 de 0 vagas", com o aviso de que está sem vagas abertas agora (o Nubank tem contas antigas assim no Greenhouse e no Workable).
- **Correções da revisão:** `robots.txt` com BOM no início agora é lido certo; `Crawl-delay` inválido é ignorado e acima de 60 s faz a coleta pular o site; resposta 429 ao `robots.txt` bloqueia o site por 10 minutos; a leitura do `robots.txt` para em 512000 bytes; a própria leitura do `robots.txt` conta como pedido ao site para a pausa; uma empresa com resposta em formato inesperado falha sozinha, sem derrubar a fonte; laço de redirecionamento não é repetido; "Adicionar" religa uma empresa desligada; o nome em "Testar empresa" é cortado em 80 caracteres.
- **Banco fechado ao parar:** o app fecha as conexões do SQLite ao desligar, e o WAL é gravado no arquivo principal.
- **Verificação ao vivo (16/12, banco temporário, sem chave do Gemini):** a coleta ao subir levou cerca de 1 min. Números por fonte (trazidas): Gupy 9, GitHub 80, CIEE 130, ProgramaThor 17, Greenhouse 1882, Lever 141, Ashby 633, Jobicy 44, Himalayas 20, We Work Remotely 25, Workable 0 e Recruitee 0 (as duas começam sem empresas). Nenhuma fonte ficou bloqueada pelo `robots.txt`. "Testar empresa" com Nubank levou 6 s e achou o Ashby com 70 de 92 vagas. O formato real da API do Workable (conta `huggingface`, 7 vagas) bate com o leitor. Ao parar, não sobrou arquivo `-wal` nem `-shm`.

---

## Próximo Passo (Do Lado do Usuário)

1. Copiar `.env.example` para `.env`.
2. Preencher `GEMINI_API_KEY` (Google AI Studio) e, opcionalmente, `ADZUNA_APP_ID`/`ADZUNA_APP_KEY`, `JSEARCH_RAPIDAPI_KEY` e `GITHUB_TOKEN`.
3. Rodar `docker compose up -d` e validar os modelos em `http://127.0.0.1:8000/usage`.
