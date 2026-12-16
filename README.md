# FindMyJob

Aplicação **100% local e privada** para ajudar quem está buscando vagas na área de tecnologia: ela coleta oportunidades de várias fontes gratuitas, calcula um score local **sem gastar IA**, aprende com as suas vagas favoritadas, resume e analisa compatibilidade sob demanda com Google Gemini (com cache), adapta seu currículo para cada vaga ou melhoria geral (PDF e DOCX compatíveis com sistemas ATS) e organiza suas candidaturas em um Kanban com alerta de follow-up.

---

## O que ele faz por você

- **Coleta automática e manual:** agrega vagas de fontes brasileiras e remotas (Gupy, GitHub Issues tech, CIEE, ProgramaThor, Greenhouse, Lever, Ashby, Workable, Recruitee, Jobicy, Himalayas, We Work Remotely) e permite cadastrar qualquer vaga manualmente.
- **Score local instantâneo (0–100, zero tokens):** ordena as vagas pelo seu perfil (tags com autocomplete, tags a evitar, idiomas com proficiência, senioridade, modelo de trabalho e região) + bônus automático pelos gostos aprendidos das suas **vagas favoritadas**.
- **IA sob demanda + Cache:** botão **Analisar e resumir vaga com IA** para você só gastar tokens quando achar necessário. Se já foi analisada para o mesmo perfil, carrega do cache local com **0 tokens gastos**.
- **Privacidade real (Zero PII para a IA):** nome, e-mail, telefone, LinkedIn, GitHub e portfólio são removidos antes de qualquer envio ao Gemini e reinseridos apenas localmente na hora de gerar os PDFs/DOCXs.
- **CV adaptado + Melhoria geral do CV:** gera currículos em PDF e DOCX de coluna única (amigável para ATS) tanto para uma vaga específica quanto pelo botão **Melhorar CV (Tags + Favoritas)**.
- **Redes sociais e canais da empresa:** extrai automaticamente links da empresa citados na vaga (LinkedIn, Instagram, GitHub, site, YouTube) sem gastar IA.
- **Termômetro de tokens no cabeçalho:** mostra tokens restantes, chamadas restantes e contagem regressiva até a renovação local e do Google AI Studio (com cores verde, âmbar, laranja e vermelho).
- **Kanban de Candidaturas:** acompanhamento de etapas (`salva`, `pendente_envio`, `enviada`, `entrevista`, `proposta`, etc.) com destaque automático para vagas paradas há mais de 15 dias.

---

## Como rodar em outro PC do zero (Passo a Passo "Mamão com Açúcar")

Você **não precisa instalar Python, bibliotecas ou banco de dados na máquina**. Tudo roda isolado dentro de um único container Docker.

### Passo 1 — Instalar o básico no PC novo

1. **Git** (para baixar o projeto):
   - Baixe em: https://git-scm.com/downloads
   - *(No Linux Ubuntu/Debian: `sudo apt install git`)*
2. **Docker Desktop** (Windows e macOS) ou **Docker Engine + Compose** (Linux):
   - Baixe em: https://www.docker.com/products/docker-desktop/
   - ⚠️ **Windows e macOS:** depois de instalar, **abra o Docker Desktop** e aguarde ele mostrar que o motor está rodando (ícone verde/estável) antes de rodar os comandos abaixo.

---

### Passo 2 — Baixar o projeto

Abra o terminal (**PowerShell** no Windows, **Terminal** no macOS/Linux) na pasta onde você costuma guardar projetos e rode:

```bash
git clone https://github.com/Vinicius-Caua/FindMyJob.git
cd FindMyJob
```

---

### Passo 3 — Criar o arquivo `.env`

O arquivo `.env` guarda apenas as suas chaves secretas **no seu computador** (ele está listado no [`.gitignore`](.gitignore) e nunca é enviado para o GitHub).

Crie uma cópia a partir do modelo `.env.example`:

- **Linux / macOS / Git Bash:**
  ```bash
  cp .env.example .env
  ```
- **Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env
  ```

---

### Passo 4 — Pegar as chaves gratuitas e colar no `.env`

Abra o arquivo `.env` com qualquer editor de texto (Bloco de Notas, VS Code, `nano`, etc.) e preencha os campos abaixo:

#### 1. `GEMINI_API_KEY` *(necessária apenas para usar análise com IA e geração de CV)*
1. Acesse o **Google AI Studio**: **https://aistudio.google.com/apikey**
2. Clique em **Criar chave de API** (Create API key), copie o código gerado e cole no `.env`:
   ```env
   GEMINI_API_KEY=cole_sua_chave_aqui
   ```
3. **Sem surpresas na fatura:** mantenha o projeto no **Nível gratuito (Free tier)** — **não** clique em *"Configurar pré-pagamento"* nem cadastre cartão de crédito. Se a cota gratuita diária acabar, a API apenas bloqueia novas chamadas (`429`) até o dia seguinte sem cobrar nada.
4. O modelo padrão já vem configurado como `GEMINI_MODEL=gemini-3.5-flash-lite` (você pode ajustar se quiser).

#### 2. `GITHUB_TOKEN` *(opcional, gratuito e muito recomendado)*
1. Acesse: **https://github.com/settings/tokens**
2. Clique em **Generate new token** → **Generate new token (classic)**.
3. Dê um nome (ex.: `FindMyJob`).
4. **NÃO marque nenhuma caixinha de permissão** (deixe tudo desmarcado = leitura apenas de repositórios públicos).
5. Clique em **Generate token**, copie o código (`ghp_...`) e cole no `.env`:
   ```env
   GITHUB_TOKEN=ghp_cole_seu_token_aqui
   ```
   - *Por que vale a pena?* Sem token, a API do GitHub limita a 60 buscas/hora; com o token público, sobe para 5.000 buscas/hora para coletar vagas de repositórios como `backend-br/vagas`, `frontendbr/vagas`, `qa-brasil/vagas`, etc.

#### 3. Campos opcionais que você pode deixar em branco
- `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` e `JSEARCH_RAPIDAPI_KEY` podem ficar **vazios**. O FindMyJob já coleta vagas de mais de 11 fontes oficiais e gratuitas sem você precisar criar conta em nenhuma plataforma de vagas.

---

### Passo 5 — Subir o sistema com Docker

Dentro da pasta `FindMyJob`, rode:

```bash
docker compose up -d
```

- Na **primeira vez**, o Docker vai baixar e montar a imagem (leva cerca de 1 a 2 minutos). Nas próximas vezes, sobe em poucos segundos.
- **Sempre que você editar o `.env` depois de já ter subido o container**, rode este comando para aplicar as novas chaves:
  ```bash
  docker compose up -d --force-recreate
  ```
- Para **parar** o sistema quando quiser:
  ```bash
  docker compose down
  ```
  *(Seus dados ficam salvos na pasta `data/` e não são apagados.)*

---

### Passo 6 — Abrir no navegador e começar a usar

Acesse no seu navegador:

**http://127.0.0.1:8000**

*(O container publica a porta apenas em `127.0.0.1`, então o sistema só pode ser acessado localmente do seu computador.)*

#### Roteiro rápido de primeiro uso:
1. **Aba `Perfil & CV`:** preencha seu nível alvo, modelo de trabalho, **Idiomas** (com proficiência), **Tags de interesse** / **Tags a evitar** (com sugestões automáticas enquanto digita), faça upload do seu CV em PDF ou DOCX (ou cole o texto) e clique em **Salvar**.
2. **Aba `Vagas`:** clique em **Atualizar agora** para buscar as vagas das fontes ativas e ver o ranking por score.
3. **Favoritar & Analisar:** clique na estrela/favorito das vagas que mais combinam com você (isso ensina o score local) e, apenas nas vagas em que quiser mais detalhes, clique em **Analisar e resumir vaga com IA**.
4. **Currículo & Candidaturas:** gere um CV adaptado por vaga ou use **Melhorar CV (Tags + Favoritas)** na aba `Perfil & CV`, depois acompanhe tudo na aba `Candidaturas`.

---

## Deixar sempre ligado

O `docker-compose.yml` já usa `restart: unless-stopped`, então o app volta sozinho depois de uma queda ou de reiniciar o PC, desde que o Docker também suba junto. Ao subir, o app confere a última coleta e, se ela tiver mais de 6 horas (ou nunca tiver rodado), faz uma coleta imediata.

- **Windows e macOS:** no Docker Desktop, ligue "Start Docker Desktop when you sign in".
- **Linux:** rode `sudo systemctl enable docker`.
- Use `docker compose down` só quando quiser desligar de propósito. Com `unless-stopped`, um container parado com `docker stop` não volta sozinho.

**Nota para Windows:** o SQLite em modo WAL numa pasta do Windows montada pelo Docker Desktop pode dar "database is locked" ou erro de I/O. O risco é maior porque a coleta ao subir pode gravar enquanto você navega (o `busy_timeout=5000` já ajuda). Se o erro aparecer, o plano B não exige mudar código: clone o repositório dentro do WSL2 e rode o `docker compose` de lá.

---

## Como levar seus dados de um PC para outro (Backup e Migração)

Todos os seus dados (banco SQLite `data/findmyjob.db`, currículos enviados e PDFs/DOCXs gerados) ficam guardados exclusivamente na pasta **`data/`** (que também é ignorada pelo Git para proteger sua privacidade).

- **Quer começar do zero no PC novo?** Não copie nada. Basta clonar o repositório, criar o `.env` e subir o Docker — o banco novo será criado automaticamente.
- **Quer levar suas vagas, perfil, tags, CVs e histórico de candidaturas para outro PC?**
  1. Pare o container no PC antigo (`docker compose down`) para garantir que o SQLite gravou tudo no disco.
  2. Copie a pasta `data/` (por pen drive, HD externo ou nuvem privada) para dentro da pasta `FindMyJob/` do PC novo.
  3. Suba no PC novo com `docker compose up -d`. Tudo estará exatamente como você deixou.

---

## Como atualizar o projeto no futuro

Quando você fizer melhorias neste PC e enviar para o GitHub, basta rodar no outro PC:

```bash
git pull
docker compose up -d --build
```

Seus dados na pasta `data/` e sua configuração `.env` continuam intactos.

---

## Problemas comuns (Troubleshooting)

| Situação | Como resolver |
| :--- | :--- |
| **Editei o `.env`, mas no site a chave aparece como inativa** | O `docker compose restart` não relê o `.env`. Rode: `docker compose up -d --force-recreate`. |
| **Quero confirmar qual modelo Gemini funciona na minha conta** | Entre na aba **Uso de IA** e clique em **Validar modelos Flash (models.list)**, ou rode `docker compose exec app python -m app.llm.check_models`. |
| **Erro de porta `8000` já ocupada** | Edite [`docker-compose.yml`](docker-compose.yml), mude `"127.0.0.1:8000:8000"` para `"127.0.0.1:8001:8000"`, rode `docker compose up -d` e acesse `http://127.0.0.1:8001`. |
| **Erro `permission denied` no Docker (Linux)** | Rode com `sudo docker compose up -d` ou adicione seu usuário ao grupo `docker` (`sudo usermod -aG docker $USER` e reinicie a sessão). |
| **Quero ver os logs em tempo real** | Rode `docker compose logs -f app`. |

---

## Arquitetura

- **Backend:** Python 3.12, FastAPI, SQLModel, SQLite em modo WAL com busca textual FTS5 (`app/db.py`, `app/models.py`).
- **Organização MVC (`Controller -> Service -> DAO`):**
  - `app/controllers/`: rotas HTTP/HTMX finas (`profile_controller`, `job_controller`, `cv_controller`, `application_controller`, `usage_controller`).
  - `app/services/`: regras de negócio (`profile_service`, `scoring_service`, `scraper_service`, `analysis_service`, `tailor_service`, `application_service`, `usage_service`, `scheduler_service`).
  - `app/daos/`: consultas SQLModel e SQLite FTS5 isoladas por domínio (`profile_dao`, `job_dao`, `application_dao`, `llm_dao`).
- **Frontend:** Jinja2 + HTMX + Alpine.js + Tailwind CSS via CDN (sem etapa de build de frontend, container único).
- **Tema escuro:** o botão de sol/lua no topo alterna entre claro e escuro, e a escolha fica salva no navegador. Na primeira visita vale o tema do sistema. Os templates usam só as classes claras do Tailwind; `app/static/dark.css` tem a versão escura de cada cor e é gerado por `python3 scripts/tema_escuro.py`. Depois de usar uma cor nova num template, rode o script; o teste `tests/test_tema_escuro.py` falha enquanto o arquivo estiver desatualizado.
- **IA & Privacidade (`app/llm/` + `app/prompts/`):**
  - Interface abstrata `LLMClient` com implementação `GeminiClient` (`google-genai`, temperatura `0.2`, `response_schema`, retry até 3x para `429`/`5xx`).
  - **Zero PII enviado à IA:** nome, e-mail, telefone, LinkedIn, GitHub e portfólio são removidos antes de qualquer chamada e reinseridos localmente no CV adaptado.
  - **Economia de tokens:** cache por `(job_id, profile_hash, prompt_version)` e `(job_id, cv_base_hash, analysis_hash)`, descrição truncada em ~6000 caracteres, limites diários configuráveis (`LLM_DAILY_CALL_LIMIT` e `LLM_DAILY_TOKEN_LIMIT`) e uso exclusivo do JSON da análise na adaptação de CV.

---

## Fórmula do Score Local (0 a 100 — sem IA)

Todos os pesos ficam centralizados em `SCORE_WEIGHTS` no arquivo [`app/config.py`](app/config.py) e executados em [`app/services/scoring_service.py`](app/services/scoring_service.py):

| Componente | Regra | Peso padrão |
| :--- | :--- | :--- |
| Base inicial | Ponto de partida | `+25` |
| Tags de interesse (título) | Cada tag encontrada no título | `+10` (teto `+45` somado com descrição) |
| Tags de interesse (descrição) | Cada tag encontrada na descrição/empresa | `+5` |
| Tags a evitar | Cada tag evitada encontrada | `-18` (teto `-40`) |
| Senioridade compatível | Mesma senioridade (ou `estagio`/`junior` para transição) | `+15` |
| Senioridade abaixo | Vaga abaixo do nível alvo | `+8` |
| Senioridade acima | 1 nível acima (`-15`) / 2+ níveis acima (`-35`) | `-15` / `-35` |
| Modelo de trabalho | `remoto`/`hibrido`/`presencial` compatível com perfil | `+10` |
| Região / Local | `brasil` ou local aceito no perfil (`+10`); `latam` (`+4`) | `+10` / `+4` |
| Recência | Publicada/vista há `<=3d` (`+10`), `<=7d` (`+6`), `<=14d` (`+3`) | `+10` / `+6` / `+3` |
| Afinidade por favoritas | Palavras-chave recorrentes nas suas vagas favoritadas | `+4` por palavra (teto `+12`) + `+3` se bater modelo de trabalho preferido |

O resultado final é limitado ao intervalo `0..100` e os motivos do score (tags que bateram e afinidade aprendida) são exibidos em cada vaga.

---

## Fontes de Vagas

### Núcleo Nacional (ativas sem chave)
- **Gupy** (`app/scrapers/gupy.py`): coleta via `__NEXT_DATA__` de `portal.gupy.io/job-search`.
- **GitHub Issues** (`app/scrapers/github_issues.py`): API REST dos repositórios configuráveis (`backend-br/vagas`, `frontendbr/vagas`, `soujava/vagas-java`, `phpdevbr/vagas`, `react-brasil/vagas`, `dotnetdevbr/vagas`, `qa-brasil/vagas`, `androiddevbr/vagas`), ignorando PRs e repositórios sem atividade recente.
- **CIEE** (`app/scrapers/ciee.py`): API JSON pública da Vitrine de Vagas (`api.ciee.org.br`), filtrada para tecnologia/estágio.
- **ProgramaThor** (`app/scrapers/programathor.py`): listagem pública de vagas tech (`/jobs` e `/jobs-city/remoto`).

### APIs Oficiais de ATS e Feeds Remotos (ativas sem chave)
- **Greenhouse** (`app/scrapers/greenhouse.py`): 24 empresas configuráveis no Brasil/LATAM/Remoto (`stone`, `c6bank`, `xpinc`, `quintoandar`, `inter`, `gympass`, `ebanx`, `vtex`, `stripe`, `datadog`, `databricks`, etc.).
- **Lever** (`app/scrapers/lever.py`): empresas configuráveis (`ciandt`, `neon`, `flashapp`, `kavak`, `loadsmart`).
- **Ashby** (`app/scrapers/ashby.py`): empresas tech modernas (`supabase`, `linear`, `posthog`, `airbyte`, `replit`, etc.).
- **Workable** (`app/scrapers/workable.py`) e **Recruitee** (`app/scrapers/recruitee.py`): APIs públicas de vagas. Começam sem empresas; adicione pela tela **Fontes** com "Testar empresa".
- As empresas de Greenhouse, Lever, Ashby, Workable e Recruitee ficam no banco (`company_board`), e cada PC tem a sua lista. Uma empresa com erro não derruba as outras.
- **Jobicy**, **Himalayas** e **We Work Remotely RSS**: vagas remotas internacionais com filtro regional (`geo=brazil`/`latam`).

### Fontes Opcionais por Variável de Ambiente (`.env`)
- **Adzuna BR** (`ADZUNA_APP_ID` + `ADZUNA_APP_KEY`): agregador oficial no Brasil (`https://developer.adzuna.com/`).
- **JSearch / Google for Jobs via RapidAPI** (`JSEARCH_RAPIDAPI_KEY`): retorna legalmente vagas indexadas no Brasil de **LinkedIn, Indeed, Glassdoor, InfoJobs, Catho e Vagas.com** via REST JSON oficial.
- **Cadastro manual** (`+ Adicionar vaga manual`) + atalho **Buscar no LinkedIn** na tela de vagas.

### Fontes Descartadas para Scraping Direto (Respeito a `robots.txt` e Termos de Uso)
- **LinkedIn, Indeed, Glassdoor, Trabalha Brasil, Coodesh, APInfo:** bloqueiam coleta automatizada via `robots.txt` e/ou Termos de Uso.
- **InfoJobs, Catho, BNE, Vagas.com.br:** proíbem expressamente robôs/crawlers/scraping nos Termos de Uso (cobertas legalmente via **Adzuna BR** e **JSearch**).
- **Nube, GeekHunter, Trampos.co, Sólides:** frontend SPA vazio ou dependente de login.
- **SmartRecruiters e Remotive:** saíram na fase 8 porque o `robots.txt` delas bloqueia a coleta.

### Fontes e robots.txt

- Toda requisição de coleta passa por uma trava que lê o `robots.txt` do site antes. Se o site não permite, a requisição não sai.
- A trava segue o grupo `findmyjob` ou, sem ele, o grupo `*`, e respeita o `Crawl-delay`.
- O `robots.txt` fica guardado por 24 h. Se o site falhar ao entregar o arquivo, o host fica bloqueado por 10 minutos.
- Redirecionamentos passam pela trava de novo, inclusive para outro domínio.
- A tela **Fontes** (menu do topo) mostra os números da última coleta de cada fonte. O botão **Testar** roda uma coleta só daquela fonte, sem mudar a "Última coleta".
- **Testar empresa** procura um nome nos cinco sistemas de recrutamento, com 1 s entre pedidos e sem salvar vagas. Se encontrar, **Adicionar** põe a empresa na próxima coleta.

> Não abra data/findmyjob.db com outro programa enquanto o app estiver rodando; use a tela Fontes, ou pare o container antes.

---

## Testes Automatizados

Os testes nunca acessam sites reais nem a API real do Gemini (usam fixtures salvas e `LLMClient` mockado):

```bash
docker compose exec -T app pytest -v
```
