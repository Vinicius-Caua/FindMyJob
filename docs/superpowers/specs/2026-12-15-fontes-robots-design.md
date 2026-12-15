# Mais fontes sem problema com robots.txt: trava de robots, empresas no banco e tela Fontes

**Data:** 15/12/2026
**Estado:** rascunho para aprovação

## 1. Por que

O Vinicius quer mais vagas no FindMyJob. Ele também quer saber se uma fonte nova funciona, sem depender de alguém abrir o banco. Ele pediu duas coisas:

- **Caminho 2:** ampliar as listas de empresas que já são consultadas (Greenhouse, Lever, Ashby).
- **Caminho 3:** fontes novas, com uma ideia para pegar as vagas **sem ter problema com o `robots.txt`**.

Entre três abordagens, ele escolheu a **A** em 15/12/2026: uma trava de robots, mais APIs públicas oficiais e uma tela "Fontes" para testar. Os e-mails de alerta (abordagem B) ficam para depois.

Os números abaixo foram medidos em 15/12/2026, na coleta do banco novo dele e em consultas às APIs públicas:

- Uma coleta com o perfil ainda vazio trouxe 2.526 vagas, sem erros. Dessas, 1.162 são do Brasil. Por nível: 162 estágio, 87 júnior, 162 pleno, 1.190 sênior e 925 sem nível.
- **Duas fontes atuais violam o `robots.txt`:**
  - **SmartRecruiters.** `api.smartrecruiters.com/robots.txt` libera só o `LinkedInBot` e tem `Disallow: /` para os demais. Ela trouxe 102 vagas.
  - **Remotive.** O `robots.txt` bloqueia a própria API. Essa fonte já está desligada por padrão.
- As outras fontes estão liberadas. GitHub, CIEE e Ashby não têm `robots.txt`: respondem 4xx, o que libera tudo pela RFC 9309. A Lever pede `Crawl-delay: 1`.
- Empresas novas com vagas, por sistema (vagas do Brasil / total):

  | Sistema | Empresa | Vagas |
  |---|---|---|
  | Greenhouse | `btgpactual` | 213/219 |
  | Greenhouse | `clara` | 66/125 |
  | Greenhouse | `jusbrasil` | 5/18 |
  | Greenhouse | `incognia` | 3/4 |
  | Ashby | `nubank` | 35/92 |
  | Lever | `swile` | 8/20 |
  | Lever | `starkbank` | 5/5 |

  No GitHub, o repositório `CocoaHeadsBrasil/vagas` (iOS) está ativo.
- **A descoberta automática por links, que fazia parte da abordagem A, não rende nada hoje.** As 2.506 vagas coletadas não têm nenhum link para página de empresa nova de Greenhouse, Lever, Ashby, Workable ou Recruitee. Os links que aparecem são das empresas já cadastradas. Por isso, a descoberta vira uma ação da pessoa: **"Testar empresa"** (seção 7.4).
- **Hoje, uma empresa com nome errado derruba a fonte inteira.** As fontes Greenhouse, Lever e Ashby percorrem a lista sem proteção por empresa: um 404 numa empresa cancela todas as outras.

## 2. Objetivos

1. **Nenhuma requisição proibida pelo `robots.txt`.** Toda requisição de coleta passa por uma trava que lê o `robots.txt` do site, obedece a ele e respeita o `Crawl-delay`.
2. **Mais empresas consultadas.** As empresas ficam no banco de cada PC. A lista padrão ganha as empresas medidas acima. A pessoa adiciona empresas novas pela tela, depois de testar.
3. **Duas fontes novas com API pública:** Workable e Recruitee. As duas são liberadas pelo `robots.txt`.
4. **Uma tela "Fontes" para testar.** Ela mostra quantas vagas cada fonte trouxe, os erros e os bloqueios. Tem um botão "Testar" por fonte e o formulário "Testar empresa".
5. **Falha isolada por empresa.** Uma empresa que falha não derruba as outras e não faz as vagas dela parecerem encerradas.

## 3. Fora do escopo

- **E-mails de alerta (IMAP).** É a abordagem B, que fica para depois.
- **Coleta de LinkedIn, Indeed, Glassdoor, Catho, InfoJobs e Vagas.com.** São as mesmas exclusões de sempre.
- **Descoberta automática por links.** A medição deu zero.
- **Qualquer forma de contornar bloqueio**, como trocar o User-Agent, usar proxy ou ignorar regras para uma fonte específica.
- **Chaves da Adzuna e da JSearch.** Essas fontes continuam como estão: opcionais, mas também passam pela trava.

## 4. O que tornaria isto um fracasso, mesmo funcionando

- **O app fazer uma requisição que o `robots.txt` proíbe**, por qualquer caminho que escape da trava.
- **Rajadas de requisições.** O "Testar empresa" e o botão "Testar" não podem martelar os sites.
- **Vagas de uma empresa que falhou, ou que foi bloqueada, virarem "provavelmente encerrada"** por falta de leitura.
- **A tela Fontes exigir que alguém abra o banco por fora.** Em 15/12, uma consulta feita por fora no banco em uso apagou o WAL do app; detalhes na seção 7.6.
- **Quebrar as cópias que já estão em uso**, ou os 117 testes atuais.

## 5. Restrições do projeto

Valem as mesmas restrições da fase 7:
- um container, porta só em `127.0.0.1:8000`, volume `./data`;
- FastAPI + SQLModel + SQLite (WAL + FTS5), Jinja2 + HTMX, APScheduler;
- camadas `controllers/` → `services/` → `daos/`;
- migrações idempotentes em `app/db.py::init_db`;
- testes com pytest, sem rede real e com HTTP simulado.

Restrições específicas desta fase:
- **Ponto único de saída.** Hoje toda requisição de coleta passa por `http_get_with_retry` (`app/scrapers/base.py`). A trava fica ali, e nenhuma fonte pode chamar `client.get` direto.
- **User-Agent fixo e honesto:** `FindMyJob/1.0 (personal-local-job-aggregator; respectful-rate-limit)`. Para o `robots.txt`, o nome do robô é `findmyjob`.
- **Nenhuma dependência nova.** O leitor de `robots.txt` é escrito no projeto. O `urllib.robotparser` não serve: não entende `*` e `$` e usa a primeira regra que casa, em vez da mais longa.
- **Cada PC tem a sua lista.** As empresas ficam no banco local, então a lista dela e a dele podem ser diferentes.
- Interface em português do Brasil.

## 6. Abordagens consideradas

| Abordagem | O que é | Decisão |
|---|---|---|
| **A** | Trava de robots, APIs oficiais (Workable, Recruitee), empresas novas, descoberta e tela Fontes | **Escolhida pelo Vinicius em 15/12.** A descoberta por links virou "Testar empresa", porque a medição deu zero. |
| **B** | A + leitura dos e-mails de alerta (LinkedIn, Indeed, Catho, InfoJobs) | Fica para depois. Cada site exige um leitor próprio que quebra quando o e-mail muda, e cada pessoa configura a sua caixa. |
| **C** | A sem descoberta | Absorvida: o "Testar empresa" cumpre o papel da descoberta com pouco custo. |

## 7. Design

### 7.1 Trava de robots

Um módulo novo, `app/scrapers/robots.py`, com a classe `RobotsGuard`. O `http_get_with_retry` consulta a trava antes de cada requisição. A regra segue a RFC 9309.

- **Busca do `robots.txt`:** `https://<host>/robots.txt`, com o mesmo cliente e o mesmo User-Agent. O próprio `robots.txt` nunca passa pela trava. O app lê no máximo 500 KiB.

- **O que fazer conforme a resposta:**

  | Resposta | Regra | Tempo de cache |
  |---|---|---|
  | 2xx | Interpretar o arquivo | 24 h |
  | Redirecionamento | O cliente segue até 5 | Conforme a resposta final |
  | 4xx | Tudo liberado | 24 h |
  | 5xx, timeout ou erro de rede | Tudo bloqueado | 10 minutos (seção 7.7) |

  O cache é por host e fica na memória do processo.

- **Grupo de regras:** vale o grupo cujo `User-agent` é `findmyjob`, sem diferenciar maiúsculas. Se não houver, vale o grupo `*`. Se nenhum dos dois existir, tudo é liberado. Grupos repetidos para o mesmo agente são somados.

- **Casamento de regras:** o caminho comparado inclui a query. `*` casa qualquer sequência e `$` marca o fim. Vence a regra mais longa. Em empate, `Allow` vence. `Disallow:` vazio não bloqueia nada.

- **Bloqueio:** a trava levanta `RobotsDisallowed(url)`. Essa exceção **não** é `httpx.HTTPError`, então o retry não tenta de novo. Mensagem: `bloqueado pelo robots.txt: <url>`.

- **Crawl-delay:** a trava guarda a hora da última requisição de cada host. Antes de cada requisição, espera até que tenha passado `max(atraso configurado da requisição, Crawl-delay)` desde a anterior. Isso inclui as tentativas de retry. Com `settings.testing`, nada espera.

- **Testes:** a trava recebe a função que busca o `robots.txt`, para os testes simularem as respostas. Nenhum ajuste de produção desliga a trava.

### 7.2 Fontes que saem

- SmartRecruiters e Remotive saem do registro de fontes (`app/scrapers/__init__.py`). Os módulos e os testes delas também saem.
- Uma migração única muda para `provavelmente_encerrada` as vagas abertas dessas duas fontes, porque o app não consegue mais confirmar essas vagas. Vagas favoritas e vagas com candidatura não mudam.
- O `PROGRESSO.md` registra as duas como descartadas por `robots.txt`.

### 7.3 Empresas no banco, com falha isolada

**Nova tabela `company_board`:**

| Campo | Conteúdo |
|---|---|
| `ats` | `greenhouse`, `lever`, `ashby`, `workable` ou `recruitee` |
| `slug` | Nome da empresa no sistema |
| `enabled` | Se a empresa entra na coleta |
| `origin` | `padrao` ou `usuario` |
| `last_status` | `ok`, `erro`, `robots` ou `vazio` |
| `last_error` | Texto do último erro |
| `last_total` | Vagas no quadro da empresa |
| `last_kept` | Vagas que passaram no filtro de Brasil, LATAM ou remoto |
| `last_checked_at` | Data da última leitura |

O par `(ats, slug)` é único.

**Semente:**
- O `init_db` insere as empresas padrão que ainda não existem na tabela. Nunca reativa uma empresa que a pessoa desligou.
- As listas padrão continuam em `app/config.py` e ganham:
  - Greenhouse: `btgpactual`, `clara`, `jusbrasil` e `incognia`;
  - Ashby: `nubank`;
  - Lever: `swile` e `starkbank`.
- Workable e Recruitee começam vazias.
- `DEFAULT_GITHUB_REPOS` ganha `CocoaHeadsBrasil/vagas`. Os repositórios do GitHub continuam no `config.py`.

**Coleta:**
- O `run_collection` passa a cada fonte de sistema de recrutamento a lista de empresas ativas da tabela.
- Cada fonte trata cada empresa separadamente: um erro ou um bloqueio por robots fica registrado naquela empresa, e o laço segue para a próxima.
- A fonte devolve, junto com as vagas, o resultado de cada empresa.
- O serviço grava esse resultado na `company_board`.

**Vagas de empresa que falhou:**
- O `mark_missing_jobs` ganha o parâmetro `skip_prefixes`. Vagas cujo `external_id` começa com `<slug>:` de uma empresa que falhou ou foi bloqueada não contam como ausentes nessa coleta.
- As fontes Greenhouse, Lever e Ashby já usam esse formato de `external_id`. As fontes novas seguem o mesmo formato.

**Fontes novas:**

| Fonte | Endpoint | Campos que a vaga usa |
|---|---|---|
| Workable | `https://apply.workable.com/api/v1/widget/accounts/<slug>` | `country`, `city`, `telecommuting` |
| Recruitee | `https://<slug>.recruitee.com/api/offers/` | `country`, `city`, `remote` |

As duas filtram vagas de Brasil, LATAM ou remoto, como as outras fontes do mesmo tipo.

### 7.4 Testar empresa

Na tela Fontes, a pessoa digita o nome de uma empresa, por exemplo "BTG Pactual".

1. **Nomes tentados no sistema:** no máximo dois.
   - Minúsculas, sem acento, só letras e números: `btgpactual`.
   - Se o nome tiver espaços, a forma com hífen: `btg-pactual`.
2. **Consulta:** o app tenta cada nome nos 5 sistemas, no máximo 10 requisições. Todas passam pela trava, com pelo menos 1 s entre elas. A consulta roda dentro da requisição HTTP, com indicador de carregamento, e leva até uns 15 s. Ela não grava vagas.
3. **Resultado por sistema:**
   - "Não encontrada";
   - "Bloqueado pelo robots.txt";
   - ou o total de vagas, as que passam no filtro e até 3 títulos de exemplo.
4. **Botão "Adicionar":** aparece em cada resultado com vagas. Ele grava a empresa com `origin=usuario` e `enabled=1`. A empresa entra na próxima coleta. Uma empresa que já está cadastrada aparece como "Já cadastrada".

### 7.5 Tela Fontes

A tela fica em `/sources`, com o item "Fontes" no menu.

**Seção 1, as fontes.** Uma linha por fonte:
- nome;
- situação: "ok", "erro", "bloqueada pelo robots.txt" ou "não configurada";
- vagas abertas no banco;
- da última coleta: trazidas, novas, atualizadas e encerradas;
- erro da última coleta.

Os números vêm de uma coluna nova, `scrape_run.source_details_json`:

```
{fonte: {fetched, new, updated, closed, error, robots_blocked}}
```

O `ScrapeReport` ganha `source_details`, preenchido durante a coleta.

**Botão "Testar" por fonte:**
- Roda a coleta só daquela fonte, com o mesmo cadeado da coleta completa e `trigger="teste"`.
- Grava as vagas normalmente.
- Devolve a linha atualizada via HTMX.
- Se houver uma coleta em andamento, mostra "Coleta em andamento, tente depois".

**Seção 2, as empresas.** Agrupadas por sistema, uma linha por empresa:
- slug;
- situação da última leitura;
- vagas que passam no filtro / total;
- data da última leitura;
- botão para ligar e desligar;
- botão "Remover", só para empresas com `origin=usuario`.

As empresas padrão só podem ser desligadas.

**Seção 3:** o formulário "Testar empresa" (seção 7.4).

### 7.6 Não abrir o banco por fora

Em 15/12, consultar o banco em uso por outro processo (`docker exec` com Python) apagou o `-wal` e o `-shm` do app. No Docker Desktop, que monta o volume via virtiofs, as travas de arquivo do SQLite não funcionam entre processos. Nenhum dado se perdeu, porque o app gravou tudo ao parar.

Duas medidas:
- **O lifespan do app chama `engine.dispose()` ao encerrar, depois de parar o agendador.** Assim o checkpoint do WAL não depende do coletor de lixo.
- **O README ganha um aviso:** "Não abra `data/findmyjob.db` com outro programa enquanto o app estiver rodando; use a tela Fontes, ou pare o container antes."

### 7.7 Decisões de detalhe (do Claude, na revisão do design)

O revisor do design levantou seis pontos. São decisões do Claude, que o Vinicius pode corrigir:

1. **A coleta de teste não conta como "última coleta".**
   - `get_last_finished_run` ignora `trigger="teste"`. Assim, o rótulo do cabeçalho e a coleta ao subir continuam olhando só as coletas completas.
   - Na tela Fontes, cada fonte mostra o resultado da coleta mais recente que a incluiu, seja completa ou de teste.
2. **"Testar" roda dentro da requisição, sem limite de tempo**, com indicador de carregamento. A Gupy pode levar cerca de 1 minuto, porque são 8 termos × 5 páginas com 1 s entre requisições. A tela avisa isso no botão da Gupy.
3. **Uma empresa desligada ou removida deixa de ser lida.**
   - As vagas abertas dela saem da lista pelo caminho normal: duas coletas sem ser vistas e viram "provavelmente encerrada".
   - `skip_prefixes` vale só para empresa que falhou ou foi bloqueada.
4. **Bloqueio por robots numa fonte que não é de sistema de recrutamento** (Gupy, GitHub, CIEE e outras):
   - Na Gupy, o bloqueio segue a regra R2, que já existe: para as requisições restantes e guarda o que já coletou. A Gupy passa a capturar `RobotsDisallowed` junto com `httpx.HTTPError`.
   - Nas demais, a fonte inteira falha naquela coleta, com a situação "bloqueada pelo robots.txt". Como hoje, uma fonte que falha não marca vagas como ausentes.
5. **Cache da trava:**
   - Respostas 2xx e 4xx ficam guardadas por 24 h.
   - Uma resposta 5xx ou um erro de rede bloqueia o host por 10 minutos, e depois o app tenta de novo. Isso substitui o "só durante esta coleta" da seção 7.1, porque a trava não sabe quando uma coleta começa.
6. **Limite do "Testar empresa":**
   - As 10 requisições contam só as chamadas às APIs.
   - As buscas de `robots.txt` são extras, mas ficam no cache. Greenhouse, Lever, Ashby e Workable usam um host fixo cada. A Recruitee usa um host por nome.
   - No pior caso são 16 requisições, sempre com pelo menos 1 s entre uma e outra, cerca de 16 s no total.

## 8. Implantação

- Neste PC: `docker compose up -d --build`. As migrações rodam sozinhas: tabela nova, coluna nova, semente e encerramento das vagas de SmartRecruiters e Remotive.
- No PC dela: chega pelo mesmo `git pull` + rebuild, depois que o push for feito. A lista de empresas dela é semeada com o padrão, e o que ela adicionar fica só no PC dela.

## 9. O que fica com quem constrói

- Visual da tela Fontes, desde que siga o padrão das outras telas (Tailwind já usado).
- Nomes internos de funções e classes, fora `RobotsGuard`, `RobotsDisallowed`, `company_board`, `source_details_json` e `skip_prefixes`, que este documento fixa.
- Divisão em arquivos dentro das camadas: um DAO novo para `company_board`, a lógica no serviço e o controller novo.
- Como passar a lista de empresas para cada fonte (atributo, argumento ou construtor), desde que a fonte não abra sessão de banco.
