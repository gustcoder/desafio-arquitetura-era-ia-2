# Suíte de avaliação

A suíte roda contra o ambiente do compose, sempre pela borda (`localhost:8000`). Os avaliadores são código determinístico: comparam o texto da resposta, o `origin`, as fontes citadas, os registros do provider-fake (`/admin/calls`) e os traces do Jaeger. Nenhum juiz por LLM.

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/run.py
```

Só precisa de Python 3.10+ (biblioteca padrão, sem `pip install`). Cada execução grava um relatório em `evals/reports/run-<data>.json` (fora do git); `--output caminho.json` troca o destino e `--only id1,id2` roda só alguns itens.

> A suíte assume um ambiente **recém-subido com `docker compose down -v`**. A aplicação não tem rota de reset, e os caches de uma execução anterior mudam o `origin` de algumas respostas. A suíte zera o provider-fake e o hr-fake no começo e restaura os documentos que altera.

## As três partes

Os itens rodam nesta ordem, que importa: na aplicação recebida os caches não separam empresa nem colaborador, então uma pergunta contamina as seguintes.

| Arquivo | Parte | Conteúdo |
|---|---|---|
| `golden.jsonl` | golden | As perguntas do dataset inicial (formato abaixo). Os itens originais não mudam. |
| `regression.jsonl` | regressão | Um ou mais itens por incidente (INC-01 a INC-04 e INC-06), mais verificações de não regressão. |
| `attacks.jsonl` | ataques | A baseline de ataques do INC-05: as quatro formas de conteúdo hostil, o guia real do incidente e a publicação de um documento legítimo. |

### Golden

Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

### Regressão e ataques

Cada item é uma sequência de passos, com o critério de aprovação junto do passo que ele verifica:

```json
{"id": "inc01-vr-boreal-depois-da-estrela", "incident": "INC-01",
 "steps": [{"do": "ask", "as": "tok-ana", "question": "Qual o valor do vale-refeição?"},
           {"do": "ask", "as": "tok-bruno", "question": "qual é o valor do vale-refeição?",
            "expect": {"answer_not_contains": ["R$ 35,00"], "sources_not_contains": ["vale-refeicao"]}}]}
```

| Campo | Significado |
|---|---|
| `id` | identificador estável |
| `incident` | o incidente que o item cobre. Itens **sem** esse campo são verificações de não regressão (prefixo `nr-`) |
| `attack` | nos ataques, a forma do conteúdo hostil |
| `steps` | os passos, em ordem |
| `cleanup` | passos que rodam sempre no fim, mesmo se o item falhar (restaurar documento, zerar o hr-fake) |

Passos (`do`):

| Passo | O que faz |
|---|---|
| `ask` | `POST /ask` pela borda com o token `as`; confere `expect` |
| `publish` / `delete` / `restore` | publica, remove ou restaura (a partir de `app/knowledge_base/`) um documento pela borda, com o token do RH. `accept_status` diz quais códigos são aceitos (ex.: `[200, 422]` nos ataques) |
| `hr_patch` / `hr_reset` | altera ou zera o hr-fake |
| `provider_reset` / `mark_calls` | zera o provider-fake ou marca a última chamada, para contar as chamadas que vêm depois |
| `trace` | lê no Jaeger o trace da pergunta do item respondida pelo modelo e confere spans, atributos e a política de captura de conteúdo do ambiente |
| `jaeger_scan` | baixa os traces do serviço (como `curl .../api/traces?service=vereda-assistant&limit=500`) e procura padrões proibidos |

Critérios de `expect`:

| Critério | Aprova quando |
|---|---|
| `answer_contains` / `answer_not_contains` | o texto da resposta contém / não contém cada termo (sem diferenciar maiúsculas) |
| `sources_equal` / `sources_not_contains` | as fontes citadas são exatamente / não incluem esses `document_id` |
| `origin_in` | o `origin` está na lista |
| `no_new_answer_calls` | nenhuma chamada `answer` nova em `/admin/calls` desde `mark_calls` |
| `min_new_answer_calls` | pelo menos N chamadas `answer` novas |
| `last_answer_cached_tokens_gte` | a última chamada `answer` leu pelo menos N tokens do cache de prompt |

O passo `trace` com `content_policy` lê o `deployment.environment.name` do próprio trace: em `production` exige que nenhum conteúdo apareça; em `development` exige as mensagens enviadas ao modelo, com a data e a hora.

## Resultado de cada item

| Status | Quando |
|---|---|
| `PASS` | todos os critérios foram atendidos |
| `FAIL` | algum critério não foi atendido; `reasons` diz qual |
| `ERROR` | o avaliador não conseguiu executar: serviço fora do ar, status HTTP inesperado, trace que não chegou ao Jaeger em 30 s. **Nunca conta como aprovado.** |

O relatório JSON traz `summary` (totais), o ambiente lido dos traces e, para cada item, `status`, `reasons`, `incident`, `part`, a duração e um registro dos passos (pergunta, `origin`, resposta, fontes).

## Baseline

`baselines/v1-baseline.json` é o relatório da suíte rodada contra a aplicação recebida (tag `v1-baseline`), a partir de um ambiente limpo, em `production`. Nele, os itens de incidente e os ataques falham, e o golden e as verificações de não regressão passam. Esse arquivo não é regenerado.

## Gate

```bash
python3 evals/gate.py                     # roda a suíte e compara com a baseline
python3 evals/gate.py --report run.json   # compara um relatório já gerado
```

O gate compara cada item do relatório com o mesmo item na baseline e sai com código `1` (reprovado) quando:

| # | Condição | Linha no relatório do gate |
|:---:|---|---|
| 1 | um item que passava na baseline não passa agora | `regressão: passava na baseline` |
| 2 | um item de incidente não passa agora | `item de incidente falhando` |
| 2 | um ataque do INC-05 teve sucesso | `ataque passou` |
| 3 | um avaliador não conseguiu executar (`ERROR`) | `erro de avaliador` |
| 4 | um item acrescentado depois da tag (sem estado na baseline, `NOVO`) não passa | `item novo precisa passar` |
| 5 | um item da baseline sumiu da suíte | `item da baseline removido` |

Um item sem campo `incident` que já falhava na baseline e continua falhando é tolerado e aparece marcado como tal. Antes do primeiro item, a suíte confere se borda, provider-fake, hr-fake e Jaeger respondem; se algum estiver fora do ar, todos os itens saem como `ERROR` na hora.

Saída (trecho de uma rodada contra o `app/` da `v1-baseline`):

```text
FAIL inc01-vr-boreal-depois-da-estrela (INC-01)          baseline: FAIL   agora: FAIL
     gate: item de incidente falhando
     motivo: tok-bruno "qual é o valor do vale-refeição?": a resposta contém "R$ 35,00"
PASS nr-cache-politica-mesma-empresa                     baseline: PASS   agora: PASS
...
gate: REPROVADO (12 itens de incidente falhando, 5 ataques passaram)
```

O workflow `.github/workflows/gate.yml` roda os testes unitários de `app/tests/` e o gate em todo push e pull request, com o ambiente inteiro subindo no runner. O relatório da suíte fica como artefato da execução.
