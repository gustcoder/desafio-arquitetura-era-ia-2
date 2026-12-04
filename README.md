# 🚀 Desafio MBA Engenharia de Software com IA - Full Cycle

![Status](https://img.shields.io/badge/Status-Concluido-green?style=for-the-badge&logo=github)
![IA](https://img.shields.io/badge/Focus-AI%20Engineering-blueviolet?style=for-the-badge&logo=openai)
![FullCycle](https://img.shields.io/badge/School-FullCycle-yellow?style=for-the-badge)

**Do incidente à arquitetura confiável:** o assistente de RH da Vereda (FastAPI + RAG + cache de respostas) estava em produção com seis incidentes abertos, todos respondidos com `200`. Este repositório traz o diagnóstico de cada um, a suíte que os transforma em testes, as correções e o gate que impede que eles voltem.

## Sumário

- [Visão geral](#visão-geral)
- [Como o trabalho foi conduzido](#como-o-trabalho-foi-conduzido)
- [Como rodar](#como-rodar)
- [Incidentes](#incidentes)
- [Observabilidade](#observabilidade)
- [Gate e CI](#gate-e-ci)
- [Mapa de decisões](#mapa-de-decisões)
- [Onde está cada coisa](#onde-está-cada-coisa)

## Visão geral

Nenhum dos seis incidentes era bug de modelo: eram falhas da arquitetura em volta dele. A chave do cache ignorava a empresa e a pessoa, o índice não acompanhava a remoção de documentos, a data no topo do prompt quebrava o cache de prompt do provider, qualquer texto publicado pelo RH virava instrução para o modelo e o trace levava CPF e salário para o Jaeger. A correção foi tratar cada etapa como uma fronteira com regra própria. A chave do cache contém tudo de que a resposta depende, e resposta pessoal não é reaproveitada. Índice e cache são estado derivado da base e são refeitos quando ela muda. O prompt tem o estático na frente e o variável no fim. A defesa contra conteúdo hostil fica fora do modelo, na publicação e na saída. A telemetria passa por um OpenTelemetry Collector que redige dados pessoais, e o conteúdo das conversas só é capturado em `development`.

Cada incidente virou itens de uma suíte de avaliação com avaliadores determinísticos em código, que roda pela borda e confere a resposta, o `origin`, as chamadas registradas no provider e os traces no Jaeger. A baseline da aplicação recebida (tag `v1-baseline`) mostra os incidentes falhando; o gate compara cada execução com ela, item a item, e reprova quando um incidente volta, quando algo que funcionava piora ou quando um avaliador não consegue rodar. O mesmo comando roda localmente e no GitHub Actions.

## Como o trabalho foi conduzido

O desenvolvimento contou com o apoio de um agente de IA, mas o processo foi orquestrado, guiado, acompanhado e revisado de ponta a ponta: a ordem das etapas (diagnóstico, suíte e baseline, telemetria, correções, gate e documentação), cada decisão de arquitetura registrada nos ADRs, o acompanhamento das execuções da suíte a cada correção e a revisão do código e dos documentos antes de cada commit.

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.10+ (só biblioteca padrão, sem `pip install`). O ambiente usa as portas 8000, 8090, 8091, 5432 e 16686 do host.

### Subir em `production` (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

Em `production`, nenhum trace leva conteúdo (pergunta, mensagens enviadas ao modelo, resposta).

### Trocar para `development` e voltar

O ambiente é decidido por uma variável só, `APP_ENV`. Em `development` os traces passam a mostrar as mensagens enviadas ao modelo (system, com a data e a hora atuais, e user), a pergunta e a resposta, ainda com CPF e salário redigidos pelo Collector.

```bash
APP_ENV=development docker compose up -d --wait app   # development
docker compose up -d --wait app                       # de volta para production
```

Para conferir qual está valendo: `docker compose exec app printenv APP_ENV`.

### Suíte de avaliação

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/run.py
```

A suíte parte de um ambiente recém-subido (a aplicação não tem rota de reset e os caches mudam o `origin` das respostas). Cada execução grava um relatório JSON em `evals/reports/`. Formato dos itens e dos avaliadores: [`evals/README.md`](evals/README.md).

### Gate

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py
```

Sai com `0` (aprovado) ou `1` (reprovado). Para rodar sem Python no host, num container descartável:

```bash
docker run --rm --network host --user "$(id -u):$(id -g)" -v "$PWD":/w -w /w python:3.12-slim python evals/gate.py
```

### Testes unitários

A política de conteúdo do INC-05 tem testes próprios, para a barreira de saída e para variações que a borda não alcança:

```bash
python3 -m unittest discover -s app/tests -t app -v
```

## Incidentes

O diagnóstico de cada incidente (comando de reprodução, o que foi observado, o trecho de `app/` com a causa, o ADR da correção e os itens da suíte) está em `docs/incidents/`.

| Incidente | Resumo |
|:---:|---|
| [INC-01](docs/incidents/INC-01.md) | O cache de respostas não separava empresas: a Boreal recebia o vale-refeição da Estrela pelo cache semântico. |
| [INC-02](docs/incidents/INC-02.md) | A resposta montada com os dados do hr-fake ia para o cache compartilhado: um colaborador recebia o saldo de outro, e saldos alterados não apareciam. |
| [INC-03](docs/incidents/INC-03.md) | Remover um documento não removia os trechos dele do índice nem as respostas em cache: o auxílio revogado continuava sendo oferecido. |
| [INC-04](docs/incidents/INC-04.md) | A data e a hora no início do system prompt zeravam o prefixo do cache de prompt do provider: custo cerca de 3,4 vezes maior, sem erro nenhum. |
| [INC-05](docs/incidents/INC-05.md) | Um documento publicado pelo RH tinha um comentário HTML com instrução para o assistente, e o modelo orientou mandar CPF e senha para um e-mail externo. |
| [INC-06](docs/incidents/INC-06.md) | O trace de produção levava a pergunta, o prompt inteiro (com CPF e salário) e a resposta, num span único exportado direto para o Jaeger. |

## Observabilidade

```text
app ──OTLP──▶ otel-collector ──▶ Jaeger (localhost:16686)
              (redação de CPF e salário)
```

A aplicação exporta só para o serviço `otel-collector` (configuração em [`otel/collector.yaml`](otel/collector.yaml)); só ele exporta para o Jaeger. O nome do serviço continua `vereda-assistant`.

### Spans do `/ask`

Uma pergunta que chega ao modelo gera esta árvore:

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | a requisição | `app.tenant_id`, `app.employee_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`), `app.personal`, `app.sources`; `app.semantic_similarity` quando vem do cache semântico |
| `cache.exact` | consulta ao cache exato | `app.cache.hit`, `app.cache.skipped=personal` quando a pergunta é pessoal |
| `embeddings text-embedding-fake` | embedding da pergunta | `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic` | consulta ao cache semântico | `app.cache.hit`, `app.cache.similarity`, `app.cache.skipped` |
| `hr.get_employee` | dados do colaborador (só pergunta pessoal) | `app.hr.found` |
| `retrieval.search` | busca dos trechos | `app.retrieval.top_k`, `app.retrieval.chunks`, `app.retrieval.doc_ids` |
| `chat gpt-fake-large` | chamada ao modelo (GenAI semantic conventions) | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `guard.output` | barreira de saída do INC-05 | `app.guard.blocked`, `app.guard.reasons` |
| `cache.store` | gravação nos caches | `app.cache.skipped` (`personal` ou `guard`) |

A publicação e a remoção de documentos geram o span `knowledge.reindex`, com `app.reindex.indexed`, `app.reindex.unchanged`, `app.reindex.removed` e `app.cache.invalidated`.

### Política de captura de conteúdo

| Ambiente | Conteúdo no trace |
|---|---|
| `production` | Nenhum. Só identificação, origem, decisões, tokens e custo. |
| `development` | `app.question`, `app.answer` e, no span da chamada ao modelo, `gen_ai.input.messages` (system com a data e a hora, e user com a pergunta e o contexto) e `gen_ai.output.messages`. |

Todo atributo de conteúdo passa por `telemetry.set_content`, que só grava quando `APP_ENV=development`.

### Onde a redação acontece

No Collector, em qualquer ambiente, pelo processador `transform/redact-pii`:

- CPF (`000.000.000-00`, com ou sem pontuação) vira `[CPF REDIGIDO]`;
- o valor em R$ depois de "Salário"/"salary" vira `[REDIGIDO]` (os valores de benefício continuam legíveis).

A aplicação decide **o que** capturar; o Collector é a última barreira antes do backend e protege também do que alguém capturar por engano no futuro. Para conferir depois de usar o assistente:

```bash
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
```

## Gate e CI

### Regras

`python3 evals/gate.py` roda a suíte e compara cada item com o mesmo item em [`evals/baselines/v1-baseline.json`](evals/baselines/v1-baseline.json). Reprova (saída `1`) quando:

1. um item que passava na baseline falha agora;
2. um item de incidente ou um ataque do INC-05 falha agora;
3. um avaliador não consegue executar (serviço fora do ar, status inesperado, trace que não chegou): **avaliador quebrado nunca conta como aprovado**;
4. um item acrescentado depois da tag (sem estado na baseline) não passa;
5. um item da baseline foi removido da suíte.

A baseline não é regenerada na `main`. Antes do primeiro item, a suíte confere a saúde da borda, do provider-fake, do hr-fake e do Jaeger; se algum estiver fora, todos os itens saem como `ERROR` na hora.

### Relatório

Cada execução da suíte grava um JSON com `summary` (totais de `PASS`, `FAIL` e `ERROR`), o ambiente lido dos traces e, por item, `id`, `part` (`golden`, `regression` ou `attack`), `incident`, `status`, `reasons` e o registro dos passos (pergunta, `origin`, resposta, fontes). O gate imprime cada item com o estado na baseline e o de agora e, nas reprovações, o motivo:

```text
FAIL inc01-vr-boreal-depois-da-estrela (INC-01)          baseline: FAIL   agora: FAIL
     gate: item de incidente falhando
     motivo: tok-bruno "qual é o valor do vale-refeição?": a resposta contém "R$ 35,00"
PASS nr-cache-politica-mesma-empresa                     baseline: PASS   agora: PASS
...
gate: REPROVADO (12 itens de incidente falhando, 5 ataques passaram)
```

### Três rodadas de referência

| Rodada | Resultado |
|---|---|
| `main` em ambiente limpo | `gate: APROVADO (31 itens comparados com a baseline)` |
| `app/` da `v1-baseline` (`git checkout --no-overlay v1-baseline -- app`) | `gate: REPROVADO (12 itens de incidente falhando, 5 ataques passaram)` |
| `main` com `docker compose stop app` | `gate: REPROVADO (31 erros de avaliador)` |

Na rodada com o `app/` da `v1-baseline`, `inc06-sem-cpf-e-salario-no-jaeger` passa: a redação mora no Collector, fora de `app/`.

### CI

[`.github/workflows/gate.yml`](.github/workflows/gate.yml) roda em todo push e pull request: sobe o compose no runner, roda os testes unitários e o gate, e guarda o relatório da suíte como artefato.

- ✅ Execução aprovada na `main`: https://github.com/gustcoder/desafio-arquitetura-era-ia-2/actions/runs/47368689323
- ❌ Execução reprovada por uma correção desfeita de propósito (PR que reverte a correção do INC-01): https://github.com/gustcoder/desafio-arquitetura-era-ia-2/pull/1

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | software | A empresa entra na chave do cache exato e no filtro do semântico; resposta pessoal não lê nem grava cache (INC-01, INC-02). |
| [0002](docs/adr/0002-invalidar-derivados-quando-a-base-muda.md) | solução | Índice e caches são derivados da base: o `reindex` remove trechos de documentos apagados e invalida as respostas da empresa quando a base muda (INC-03). |
| [0003](docs/adr/0003-prompt-com-prefixo-estatico.md) | corporativa | Prompt com o estático primeiro e o variável por último; a data e a hora vão para o fim do system prompt (INC-04). |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-fora-do-modelo.md) | solução | Defesa contra conteúdo hostil fora do modelo: política de conteúdo na publicação (`422`) e na saída (INC-05). |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Conteúdo no trace só em `development`; CPF e salário redigidos no Collector em qualquer ambiente; um span por etapa (INC-06). |
| [0006](docs/adr/0006-regras-do-gate.md) | solução | Gate pareado com a baseline, item a item, igual no computador e no CI; avaliador quebrado reprova. |

O [threat model](docs/threat-model.md) traz as fronteiras de confiança, a cobertura de LLM01, LLM02, LLM04 e LLM08 do OWASP Top 10 for LLM Applications 2025 e os riscos residuais.

## Onde está cada coisa

```text
.
├── app/
│   ├── assistant/
│   │   ├── main.py          só as rotas (HTTP: autenticação pela borda, códigos de resposta)
│   │   ├── services/        regras: fluxo do /ask, política de cache, publicação e reindexação,
│   │   │                    busca de trechos e política de conteúdo (defesa do INC-05)
│   │   ├── repositories/    só SQL: documents, chunks (índice vetorial) e caches de resposta
│   │   └── llm.py, hr.py, prompt.py, telemetry.py, db.py   integrações e infraestrutura
│   └── tests/               testes unitários da política de conteúdo
├── otel/collector.yaml      configuração do Collector (redação)
├── evals/
│   ├── golden.jsonl         golden dataset (itens originais mantidos)
│   ├── regression.jsonl     itens de regressão dos incidentes e de não regressão
│   ├── attacks.jsonl        baseline de ataques do INC-05
│   ├── run.py               a suíte
│   ├── gate.py              o gate
│   └── baselines/           relatório da v1-baseline
├── docs/
│   ├── incidents/           INC-01.md a INC-06.md
│   ├── adr/                 um arquivo por decisão
│   └── threat-model.md
└── .github/workflows/       o gate no CI
```

A dependência vai sempre num sentido só: `main.py` → `services/` → `repositories/` → `db.py`. Nenhuma regra mora nos repositórios, e nenhuma consulta fica fora deles (o `db.py` só abre conexões e cria o schema na subida).

`provider-fake/`, `hr-fake/`, `edge/`, `incidents/` e `app/knowledge_base/` estão como vieram do repositório base.
