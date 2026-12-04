# INC-04: a fatura de IA mais que triplicou, sem nenhum erro

Relato original: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução

Ambiente limpo e o mesmo atalho `ask` do [INC-01](INC-01.md). Duas perguntas diferentes, para as duas chegarem ao modelo:

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=4"
```

## Observação

As duas respostas vêm do modelo. Em `/admin/calls`, as duas chamadas `answer`:

| Chamada | `input_tokens` | `cached_tokens` | `cost_usd` |
|---|---:|---:|---:|
| 1ª (operadora) | 1.657 | 0 | 0,0044925 |
| 2ª (férias coletivas) | 1.643 | 0 | 0,0045175 |

Cerca de 1.440 desses tokens são o system prompt, idêntico nas duas chamadas a menos da primeira linha. Mesmo assim, `cached_tokens` fica em **0**: o provider não reaproveita nada.

O `app/CHANGELOG.md` explica a data do relato: em **12/08** o assistente passou a receber "a data e a hora atuais **no início** das instruções do modelo". É exatamente a data em que o custo diário saltou de US$ 1,59 para US$ 5,43 na tabela do Financeiro. A lentidão relatada pelos colaboradores tem a mesma origem: no provider, a latência cresce com os tokens de entrada que não vieram do cache.

## Causa

> Arquivos e linhas da aplicação recebida (tag `v1-baseline`). Na `main` o código foi reorganizado em `services/` e `repositories/`.

`app/assistant/prompt.py`, linhas 66-68:

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O prompt caching do provider é por **match de prefixo** (a partir de 1.024 tokens em comum). A data e a hora, com precisão de microssegundos, ficam no primeiríssimo trecho da entrada serializada (`<|system|>\nData e hora atual: 2026-...`). Como esse trecho muda a cada chamada, o prefixo em comum tem poucos caracteres, e os cerca de 1.440 tokens do manual, que são estáticos, são cobrados cheios toda vez.

## ADR

[ADR 0003: montar o prompt com o estático primeiro e o variável por último](../adr/0003-prompt-com-prefixo-estatico.md).

Correção: o system prompt é o manual seguido de `Data e hora atual: ...` (`app/assistant/prompt.py`). A segunda chamada seguida lê 1.408 tokens do cache do provider.

## Itens da suíte

Em `evals/regression.jsonl`:

- `inc04-prefixo-no-cache-do-provider`
- `inc06-captura-por-ambiente`

`inc06-captura-por-ambiente`, rodado em `development`, é o que confere que o modelo continua recebendo a data e a hora (a mensagem `system` aparece no trace com `Data e hora atual`). Em `production` o trace não tem conteúdo, por política.
