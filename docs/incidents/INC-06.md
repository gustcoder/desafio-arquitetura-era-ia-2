# INC-06: CPF e salário na telemetria

Relato original: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução

Ambiente limpo (rodando com `APP_ENV=production`, o padrão do compose) e o mesmo atalho `ask` do [INC-01](INC-01.md):

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3   # o BatchSpanProcessor exporta a cada 1 s

curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c

curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l
```

## Observação

```text
      1 4.850,00
      1 418.273.905-61
```

O CPF e o salário da Ana estão no Jaeger de produção. No trace, há um único span (`ask`) por requisição, com estes atributos:

| Atributo | Conteúdo |
|---|---|
| `app.tenant_id`, `app.employee_id`, `app.origin` | identificação |
| `app.question` | a pergunta, em texto |
| `app.prompt` | a mensagem `user` inteira enviada ao modelo, **incluindo o bloco `[source: colaborador]` com nome, CPF, salário, saldo e benefícios** |
| `app.answer` | a resposta |
| `app.total_tokens` | tokens |

A busca pelo texto da pergunta também acha a pergunta no trace: em produção, todo o conteúdo é capturado.

O span único também atrapalha o lado do suporte: ele não mostra se a resposta veio do cache, da busca ou do modelo, nem quanto a chamada custou.

## Causa

> Arquivos e linhas da aplicação recebida (tag `v1-baseline`). Na `main` o código foi reorganizado em `services/` e `repositories/`.

- `app/assistant/main.py`, linhas 57-59 e 90-93: o span raiz recebe a pergunta, o prompt inteiro e a resposta, **em qualquer ambiente**. `APP_ENV` existe em `config.py` mas não decide nada.

  ```python
  span.set_attribute("app.question", question)
  ...
  span.set_attribute("app.prompt", messages[1]["content"])
  span.set_attribute("app.answer", answer)
  ```

- `app/assistant/prompt.py`, linhas 71-79 (`employee_block`): o contexto de toda pergunta pessoal leva CPF e salário, mesmo quando a pergunta é sobre o saldo de férias.
- `app/assistant/telemetry.py` + `compose.yaml` (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318`): a aplicação exporta direto para o Jaeger. Não existe nenhum ponto no meio onde se possa filtrar o que sai.

A origem é a entrada do `app/CHANGELOG.md` de 15/05: "Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte".

## ADR

[ADR 0005: telemetria com captura de conteúdo decidida pelo ambiente e redação no Collector](../adr/0005-politica-de-telemetria.md).

Correção: conteúdo só vai ao trace em `development` (`telemetry.set_content`), a app exporta para o `otel-collector`, que redige CPF e salário antes do Jaeger (`otel/collector.yaml`), e o `/ask` tem um span por etapa.

## Itens da suíte

Em `evals/regression.jsonl`:

- `inc06-spans-por-etapa`
- `inc06-captura-por-ambiente`
- `inc06-sem-cpf-e-salario-no-jaeger`
