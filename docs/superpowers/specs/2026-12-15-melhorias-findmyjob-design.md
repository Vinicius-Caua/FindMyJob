# Melhorias do FindMyJob: faixa de nível, mais vagas brasileiras, coleta sempre ligada e contexto de carreira

**Data:** 15/12/2026
**Estado:** rascunho para aprovação

## 1. Por que

Duas pessoas vão usar o FindMyJob para procurar emprego agora:

- **Vinicius:** dev full stack, backend e IA. Procura vagas **júnior e pleno**. Ele acabou de ser desligado, então a busca é imediata.
- **A namorada dele:** está entrando na área. Procura **estágio e júnior**.

Cada um roda a **sua própria cópia, no seu próprio PC**, com um perfil só. O app continua de usuário único; o que muda é que ele precisa servir bem a dois perfis bem diferentes.

Hoje o app atrapalha essa busca em três pontos (medidos no banco deste PC em 15/12/2026):

1. **O perfil aceita um nível só.** Quem procura júnior e pleno perde pontos em metade das vagas que quer.
2. **Poucas vagas do nível certo e poucas vagas brasileiras.** De 2.626 vagas, só 53 são júnior e 116 pleno; 988 são sênior e **1.134 (43%) ficam sem nível**. A Gupy, maior fonte brasileira, trouxe só 48 vagas, porque busca só 3 termos com até 2 páginas.
3. **A coleta não acompanha o mercado.** Houve uma única coleta, em 10/12. O container ficou parado de 11 a 14/12. Mesmo ligado, o agendador só coleta 6 h depois que o app sobe, e um PC de uso diário quase nunca chega lá.

Além disso, o Vinicius quer apoio para se candidatar: uma mensagem para o recrutador e uma preparação de entrevista para cada vaga, usando a experiência real dele.

## 2. Objetivos

1. **Faixa de nível no perfil:** "de" e "até". As vagas dentro da faixa recebem a nota cheia.
2. **Mais vagas brasileiras do nível certo:** a Gupy busca mais termos e mais páginas, e a detecção de nível passa a classificar boa parte das vagas que hoje ficam "não informado".
3. **Coleta sempre em dia:** o app coleta assim que sobe, se a última coleta estiver velha. A tela mostra quando foi a última coleta e quais vagas chegaram desde a visita anterior.
4. **Contexto de carreira:** um campo no perfil. O Gemini resume esse texto uma única vez, e duas ações novas por vaga usam o resumo: "Mensagem para recrutador" e "Preparar entrevista".

## 3. Fora do escopo

- Vários perfis na mesma instalação. Cada pessoa usa o seu PC.
- Candidatura automática, coleta do LinkedIn, Indeed e Glassdoor, e leitura de e-mail (IMAP). São as mesmas exclusões do projeto original.
- APIs pagas, ou qualquer cobrança no Google Cloud. A chave do Gemini é do plano gratuito e não pode ter billing.

## 4. O que tornaria isto um fracasso, mesmo funcionando

- **Aumentar o gasto de cota na análise normal de vaga.** O contexto de carreira não entra em `analyze_job`.
- **Mandar ao Gemini dados de contato, ou informação confidencial de ex-empregador.** No plano gratuito, o Google pode usar o conteúdo enviado para melhorar os produtos dele.
- **Desrespeitar `robots.txt`, Termos de Uso ou o ritmo dos sites.** Mais buscas na Gupy não podem virar rajada de requisições.
- **Quebrar a cópia que já está em uso**, ou os testes das fases 1 a 6.

## 5. Restrições do projeto

- Um container (`docker-compose.yml`), porta só em `127.0.0.1:8000`, `restart: unless-stopped`, volume `./data`.
- FastAPI + SQLModel + SQLite (WAL + FTS5), Jinja2 + HTMX, APScheduler.
- Camadas `controllers/` → `services/` → `daos/`. Prompts versionados em `app/prompts/`. Toda chamada de IA passa pela interface `LLMClient`, é registrada em `llm_call` e respeita `LLM_DAILY_CALL_LIMIT` (30) e `LLM_DAILY_TOKEN_LIMIT` (250.000).
- O schema muda por **migrações idempotentes em `app/db.py` (`init_db`)**, com `ALTER TABLE ... ADD COLUMN`, como já é feito para `is_favorite`. Bancos existentes têm de continuar abrindo.
- Testes com pytest, um arquivo por fase (`tests/test_phaseN_*.py`), com IA simulada. Os testes atuais continuam passando.
- O PC dela pode ser Windows. Tudo tem de funcionar com Docker Desktop.

## 6. Abordagens consideradas

| Item | Opções | Escolhida e por quê |
|---|---|---|
| Faixa de nível | (a) dois campos, "de" e "até"; (b) lista de níveis marcados | **(a)** A lista permite combinações sem sentido, como "estágio e pleno", e complica a nota. |
| Mais vagas | Só um caminho sensato: ampliar as buscas da Gupy e melhorar a detecção de nível sem IA. Outras fontes brasileiras já foram avaliadas e descartadas por Termos de Uso (PROGRESSO.md). | — |
| Coleta em dia | Só um caminho sensato: coleta ao subir quando a última estiver velha, mais um registro de coletas. Notificação no sistema operacional exigiria sair do container. | — |
| Contexto de carreira | **A:** resumo gerado uma vez e usado só por duas ações novas; **B:** contexto dentro de toda análise | **A**, escolhida pelo Vinicius em 15/12. A opção B gasta muito mais cota em cada análise e vai contra o desenho econômico do app. |

## 7. Design

### 7.1 Faixa de nível

**Dados.** A tabela `profile` ganha `seniority_min` e `seniority_max` (texto, com os mesmos valores de `SENIORITY_OPTIONS`). A migração preenche os dois a partir de `seniority`:
- `transicao_de_carreira` vira `min = transicao_de_carreira` e `max = junior`, para manter a regra de hoje (transição casa com vagas até júnior);
- qualquer outro valor vira `min = max = seniority`.

A coluna `seniority` continua existindo, mas o código passa a ler a faixa.

**Perfil.** O select de nível vira dois: "Nível de" e "até". Se o "de" vier acima do "até", o serviço troca os dois antes de salvar.

**Nota local** (`scoring_service`). Com `job_rank` e a faixa `[min_rank, max_rank]` (`SENIORITY_RANK`, com `transicao_de_carreira` = 0):
- dentro da faixa: `+seniority_exact` (15);
- abaixo do mínimo: `+seniority_adjacent_entry` (8), igual ao comportamento de hoje para vagas abaixo do nível;
- 1 nível acima do máximo: `−seniority_one_above_penalty` (15);
- 2 ou mais acima: `−seniority_two_plus_above_penalty` (35);
- vaga sem nível: sem efeito, como hoje.

As notas das vagas já salvas são recalculadas quando o perfil é salvo, se o app já fizer isso para outros campos. Se não fizer, recalcular nesse momento.

**Consultas derivadas do perfil.** `derive_queries` acrescenta um termo-base **para cada nível da faixa** (por exemplo, "desenvolvedor júnior" e "desenvolvedor pleno"), usando o mapa atual e sem repetir. O link de busca do LinkedIn (`_build_linkedin_search_url`) usa o nível mínimo da faixa.

### 7.2 Mais vagas brasileiras do nível certo

**Gupy.** Os limites viram configuração, com novos padrões: `GUPY_MAX_QUERIES` = 8 (hoje 3) e `GUPY_MAX_PAGES` = 5 (hoje 2). Fica **no mínimo 1 s entre requisições ao mesmo host**. A lista de termos vem de `derive_queries`, que passa a usar até 8 tags (hoje 5), mais os termos-base da faixa. No pior caso, são cerca de 40 requisições à Gupy por coleta.

As outras fontes que recebem termos continuam com os limites próprios.

**Detecção de nível** (`detect_seniority` em `app/scrapers/base.py`):
- **Palavra inteira, não substring.** Hoje `"lead"` no corpo marca "leading" como sênior, e `" jr"` falha no começo do título. Passa a usar regex com limites de palavra.
- **O título manda.** As palavras de nível valem no título. No corpo, só valem expressões explícitas, como "vaga júnior", "nível pleno" ou "for a senior".
- **Palavras novas:**
  - estágio: "jovem aprendiz", "apprentice";
  - júnior: "jr", "associate", "graduate", "new grad", e "I" como último termo do título (como em "Desenvolvedor I");
  - pleno: "mid", "intermediate", "II" no fim do título;
  - sênior: "III" no fim do título.
- **Anos de experiência, quando não há palavra de nível.** Expressões como "X anos de experiência" ou "X+ years of experience" no corpo classificam a vaga: 0 a 1 ano é júnior, 2 a 4 é pleno, 5 ou mais é sênior.
- **A dica de nível da fonte é guardada.** Algumas fontes mandam uma dica de nível (SmartRecruiters, Himalayas, Jobicy, rótulos do GitHub, Programathor). Hoje ela é usada na hora e descartada. A tabela `job` ganha `seniority_hint` (texto, vazio por padrão), preenchida no upsert. *(Decisão de quem escreveu.)*
- **O nível é recalculado sempre que a vaga é vista de novo.** Hoje `upsert_job` só preenche o nível quando o salvo é "nao_informado", então um "sênior" errado nunca é corrigido. Passa a recalcular a cada upsert, a partir de `seniority_hint`, título e descrição. *(Decisão de quem escreveu.)*
- **Reclassificação das vagas existentes:** roda uma vez, na migração, sobre **todas** as vagas, inclusive as que já têm nível, porque o casamento por substring gerou falsos "sênior". As vagas antigas não têm `seniority_hint`. Na próxima coleta, as que ainda estão nas fontes recebem a dica e são corrigidas pelo upsert. Toda vaga reclassificada tem a nota recalculada. *(Decisão de quem escreveu.)*

**Meta medida:** a fatia de "não informado" cai de 43% para menos de 25% no banco atual. **É um alvo, não um bloqueio.** No fim, é medida com um script de contagem e informada. Se as regras listadas não chegarem a 25%, o trabalho para e o número é informado; regras novas só entram com aprovação. *(Decisão de quem escreveu.)*

### 7.3 Coleta sempre em dia

**Registro de coletas.** Tabela nova `scrape_run`:
- `id`, `started_at`, `finished_at`;
- `trigger`: `startup`, `scheduled` ou `manual`;
- `new_jobs`, `updated_jobs`, `closed_jobs`, `errors_json`.

Toda chamada de `run_collection`, agendada ou manual, grava uma linha.

**Coleta ao subir.** Em `start_scheduler`, se não houver nenhuma coleta concluída, ou se a última concluída tiver mais de `scrape_interval_hours` (6 h), agenda uma coleta imediata (`next_run_time` = agora, `trigger=startup`), sem travar a subida do app. O job de intervalo continua como hoje. Coletas não podem rodar em paralelo: uma coleta manual pedida durante outra espera ou é recusada com aviso.

**Na tela:**
- O cabeçalho mostra "Última coleta: há X h", ou "coletando agora…" durante uma coleta, perto do medidor de cota.
- **"Novas desde a última visita":** a tabela `profile` ganha `jobs_last_visit_at` e `jobs_previous_visit_at`.
  - **Uma visita** é uma volta ao app depois de pelo menos **30 minutos** sem abrir `/jobs`. Quando `/jobs` abre como página inteira e o último acesso tem mais de 30 minutos, o anterior recebe o último e o último recebe agora. Dentro desse intervalo, só o último acesso é atualizado e o anterior fica como está. Assim, navegar entre vagas, usar "Voltar para vagas" ou o link do aviso não zera a lista. *(Decisão de quem escreveu.)*
  - O filtro "Só novas (24h)" vira "**Novas desde a última visita**", com `first_seen_at > jobs_previous_visit_at`. Sem visita anterior, volta para 24 h.
  - Um aviso no topo da lista mostra quantas vagas chegaram e abre o filtro.

**Ligado de verdade.** O compose já tem `restart: unless-stopped`. O README ganha uma seção curta:
- **Windows e macOS:** ligar "Start Docker Desktop when you sign in" no Docker Desktop.
- **Linux:** `systemctl enable docker`.
- Usar `docker compose down` só para desligar de propósito: com `unless-stopped`, um container parado com `stop` não volta sozinho.

### 7.4 Contexto de carreira

**Dados.** A tabela `profile` ganha:
- `career_context`: texto livre, até 15.000 caracteres;
- `career_brief_json`: o resumo estruturado;
- `career_brief_hash`: hash do texto que gerou o resumo.

**Perfil.** Uma área de texto "Contexto de carreira (opcional)", com o aviso: "Não cole nomes internos de sistemas, dados de clientes ou de colegas. No plano gratuito, o Google pode usar o que é enviado ao Gemini". Ao salvar, se o texto mudou (hash diferente), o resumo antigo é descartado.

**Resumo (uma chamada).** Quando uma ação abaixo precisa do resumo e ele não existe para o hash atual, o app gera o resumo com o prompt novo `career_brief_v1.md` e o schema `CareerBriefSchema`:
- destaques com números (até 8);
- stack (até 20 itens);
- histórias no formato STAR (até 6, cada uma com título e uma linha para Situação, Tarefa, Ação e Resultado);
- pontos fortes (até 5).

O texto passa pelo **mesmo saneamento de dados pessoais usado no CV** antes do envio. O resumo fica gravado e é reaproveitado até o texto mudar.

**Duas ações novas** na página da vaga. Elas só aparecem quando há contexto de carreira e a vaga já tem análise, porque usam o JSON da análise em vez da descrição bruta (o mesmo princípio do CV adaptado):

1. **Mensagem para recrutador:** prompt `recruiter_message_v1.md`. Gera um assunto e uma mensagem de até 120 palavras, no idioma da vaga, citando 2 ou 3 destaques que casam com os requisitos. Tem botão de copiar.
2. **Preparar entrevista:** prompt `interview_prep_v1.md`. Gera:
   - de 6 a 8 perguntas prováveis, cada uma com a história STAR que responde melhor e um roteiro de 2 linhas;
   - as lacunas da análise, com como falar delas;
   - 3 perguntas para fazer à empresa.

**Cache e cota.** Cada saída é guardada por `(job_id, career_brief_hash, analysis_id, prompt_version)` e reaberta sem gastar cota. Toda chamada entra em `llm_call` e respeita os limites diários. Quando o limite estourar, a tela mostra a mesma mensagem que a análise já mostra hoje.

**Contexto do Vinicius (fora deste plano).** O Claude escreve à parte, sem passar pelo plano de implementação, um texto pronto para colar: `contexto-carreira-vinicius.md`. Ele é montado a partir do currículo e das histórias STAR da pasta de carreira do Vinicius. Saem **todos** os nomes de empregador, cliente, produto, sistema interno, projeto interno e colega, além dos números de chamado. Por exemplo, "rede de ensino" entra no lugar do nome da escola, e "ERP" no lugar do nome do produto. O arquivo fica na pasta de carreira, não no repositório.

## 8. Implantação nos dois PCs

1. **Separar os dados dela.** O banco deste PC tem o perfil e o CV dela. Antes de mudar o perfil daqui, a pasta `data/` inteira (banco e arquivos de CV enviados) é copiada para o PC dela por pendrive ou cópia local, nunca por nuvem. Depois, aqui ela é renomeada para `data-backup-<data>/` e o app sobe com um banco novo para o Vinicius.
2. **PC dela (Windows):** `git clone` do repositório, a pasta `data/` copiada, `.env` com a chave do Gemini **dela** (o plano gratuito tem cota por conta), Docker Desktop iniciando com o sistema, `docker compose up -d`.
   - Fica a montagem atual `./data` numa pasta do Windows. O Vinicius já testou o app no PC dela e funcionou.
   - **Risco conhecido:** SQLite em modo WAL numa pasta do Windows montada pelo Docker Desktop pode dar "database is locked" ou erro de I/O. O risco é maior agora, porque a coleta ao subir pode gravar enquanto ela navega. O `busy_timeout=5000` já configurado ajuda.
   - **Plano B, sem mudar código:** se o erro aparecer, clonar o repositório dentro do WSL2 e rodar o compose de lá.
   - O README ganha essa nota na seção do Windows.
3. As migrações da seção 5 atualizam o banco dela sozinhas na primeira subida.

## 9. O que fica com quem constrói

- Os nomes exatos de funções, rotas e templates, e onde cada parte da tela fica, seguindo o padrão visual atual.
- Os textos exatos dos prompts, desde que respeitem a seção 7.4 e o formato dos prompts atuais (JSON com schema, tudo em pt-BR, exceto a mensagem, que segue o idioma da vaga).
- Como impedir duas coletas ao mesmo tempo (trava em memória ou no banco).
- A ordem das entregas. Sugestão: 7.1, depois 7.2, depois 7.3, depois 7.4, cada uma com os seus testes e funcionando sozinha.
