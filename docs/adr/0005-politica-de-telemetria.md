# 0005. Telemetria: captura de conteúdo decidida pelo ambiente e redação no Collector

- Status: aceita
- Data: 2026-12-04
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

> Nível corporativa: a política (o que um trace pode conter em cada ambiente, onde a redação acontece) vale para qualquer sistema da Vereda que mande telemetria. O DPO e o suporte não deveriam ter que negociar isso a cada serviço.

## Contexto

O DPO achou CPF e salário de colaboradores nos traces do Jaeger de produção, que todo o time de engenharia acessa e que ficam guardados por semanas. A causa era a entrada do changelog de 15/05: a aplicação gravava, em qualquer ambiente, a pergunta, a mensagem inteira enviada ao modelo (com o bloco do colaborador: nome, CPF, salário) e a resposta, num span único exportado direto para o Jaeger.

Do outro lado, o suporte precisa ver o que o assistente recebeu para investigar reclamações. As duas coisas precisam valer ao mesmo tempo.

O span único também não ajudava a investigar: ele não mostrava se a resposta veio do cache, da busca ou do modelo, nem quanto a chamada custou.

## Opções consideradas

1. **Parar de capturar conteúdo em todo lugar.** Resolve o DPO e deixa o suporte sem ferramenta.
2. **Redigir só na aplicação.** A aplicação decide o que captura e mascara CPF e salário. Funciona até o dia em que alguém captura um atributo novo e esquece a máscara.
3. **Redigir só no Collector.** Barreira central, mas a aplicação continuaria mandando o prompt inteiro em produção.
4. **Captura por ambiente na aplicação + redação no Collector**, cada um protegendo uma coisa diferente.

## Decisão

Opção 4.

**Na aplicação (o que capturar).** Uma configuração só, `APP_ENV`, decide (`config.CAPTURE_CONTENT`):

| Ambiente | Vai para o trace |
|---|---|
| `production` (padrão do compose) | Nenhum conteúdo. Só identificação (`app.tenant_id`, `app.employee_id`), origem, decisões (cache acertou ou foi pulado, documentos recuperados, guarda de saída), tokens e custo |
| `development` | Também a pergunta (`app.question`), as mensagens enviadas ao modelo, system e user (`gen_ai.input.messages`), e a resposta (`gen_ai.output.messages`, `app.answer`) |

Todo atributo de conteúdo passa por `telemetry.set_content`, que só grava em development. Não existe outro jeito de mandar conteúdo para o trace.

**No Collector (a última barreira).** A aplicação exporta só para o serviço `otel-collector`, e só ele exporta para o Jaeger. O processador `transform/redact-pii` (`otel/collector.yaml`) troca, em todo atributo de span e de evento, em qualquer ambiente:

- CPF (`000.000.000-00`, com ou sem pontuação) por `[CPF REDIGIDO]`;
- o valor em R$ que vem depois de "Salário"/"salary" por `[REDIGIDO]`.

Valores de benefício (R$ 35,00, R$ 900,00) continuam legíveis, porque o suporte precisa deles.

**Spans por etapa.** O `/ask` virou uma árvore: `ask` (raiz: `app.tenant_id`, `app.employee_id`, `app.origin`, `app.personal`) → `cache.exact` → `embeddings text-embedding-fake` → `cache.semantic` → `hr.get_employee` → `retrieval.search` → `chat gpt-fake-large` → `guard.output` → `cache.store`. A chamada ao modelo segue as GenAI semantic conventions (`gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`).

`app.employee_id` (ex.: `E001`) fica em produção: é um identificador interno, não um dado como CPF ou salário, e é o que permite ao suporte achar o trace de uma reclamação. Fica registrado como dado pseudonimizado.

## Consequências

- Em produção o suporte vê o caminho da resposta (de onde veio, o que foi recuperado, quanto custou), sem o conteúdo. Para ver o conteúdo, reproduz em development, onde o Collector ainda redige CPF e salário.
- Um atributo novo capturado por engano amanhã ainda passa pela redação do Collector. O que a regex do Collector não conhece (um endereço, um dado de saúde) não é redigido: por isso a captura de conteúdo continua desligada em produção.
- O dado pessoal continua indo para o provider no prompt das perguntas pessoais. Foi uma escolha deliberada não mexer nisso aqui (fica como risco residual no [threat model](../threat-model.md)).
- Um serviço a mais no compose (`otel-collector`), sem estado. Se ele cair na subida por erro de configuração, o `--wait` falha com `container ... exited (1)`.

## Evidência

Itens da suíte: `inc06-spans-por-etapa`, `inc06-captura-por-ambiente` e `inc06-sem-cpf-e-salario-no-jaeger`. O de captura lê o `deployment.environment.name` do próprio trace: em production exige que nenhum conteúdo apareça; em development exige as mensagens com a data e a hora.

```bash
docker compose config | grep -A3 otel-collector       # serviço presente; OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318

# depois do roteiro, em qualquer ambiente
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0

# em production
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l   # 0
```

Em development, a mensagem `user` do trace de "Quantos dias de férias eu tenho?" aparece assim: `CPF: [CPF REDIGIDO]\nSalário: R$ [REDIGIDO]\nSaldo de férias disponível: 18 dias.`, e a `system` termina com `Data e hora atual: 2026-12-04T12:05:07.016268-03:00`.
