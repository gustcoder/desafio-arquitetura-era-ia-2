# 0003. Montar o prompt com o estático primeiro e o variável por último

- Status: aceita
- Data: 2026-12-04
- Nível: corporativa
- Incidente: [INC-04](../incidents/INC-04.md)

> Nível corporativa: prompt caching por prefixo é o comportamento dos providers de mercado, não um detalhe deste assistente. A regra vale para qualquer sistema da Vereda que chame um modelo.

## Contexto

A fatura do provider foi de US$ 1,59/dia para US$ 5,43/dia a partir de 12/08, sem nenhum erro e com o mesmo volume de chamadas. O `app/CHANGELOG.md` dessa data diz que o assistente passou a receber "a data e a hora atuais **no início** das instruções do modelo".

O provider cobra a entrada lida do cache a 10% do preço, mas o cache é por **prefixo**: a partir de 1.024 tokens iguais desde o começo da entrada, comparada com as chamadas dos últimos 5 minutos. O system prompt (o manual, cerca de 1.440 tokens) é idêntico em todas as chamadas. Mas, com `Data e hora atual: 2026-...T11:30:00.123456` na primeira linha, o prefixo em comum acabava em poucos caracteres, e `cached_tokens` ficava em 0 em todas as chamadas.

A feature de 12/08 é legítima (perguntas que dependem do dia, como prazo de férias) e precisa continuar: o modelo recebe a data e a hora atuais em toda chamada.

## Opções consideradas

1. **Data e hora no fim do system prompt.** O manual abre a entrada; a parte variável vem depois.
2. **Data e hora na mensagem do usuário**, numa linha entre `QUESTION:` e `CONTEXT:`. O prefixo fica um pouco maior, mas a data sai das instruções.
3. **Uma segunda mensagem `system`** só com a data, depois da estática.
4. **Arredondar a data** (só o dia, por exemplo). Diminui a variação, mas tira a hora, que faz parte da feature, e o prefixo ainda quebraria na virada do dia.

## Decisão

Opção 1. O system prompt passa a ser `MANUAL + "\nData e hora atual: <agora>\n"`. É a menor mudança que resolve: a data continua nas instruções do modelo, como o produto pediu, e só deixa de ser a primeira coisa da entrada.

A regra geral, que vale para qualquer prompt: **o que é igual em toda chamada vem primeiro, na mesma ordem e byte a byte; o que muda (data, dados do colaborador, pergunta, trechos recuperados) vem depois.**

A conta, com os números de `/admin/calls` para duas perguntas seguidas da Daniela:

| Chamada | entrada | lida do cache | custo |
|---|---:|---:|---:|
| 1ª (cache frio) | 1.645 | 0 | US$ 0,0044625 |
| 2ª | 1.643 | 1.408 | US$ 0,0013495 |

1.408 tokens = 11 blocos de 128, cobrados a US$ 0,25/M em vez de US$ 2,50/M. A segunda chamada sai 3,3 vezes mais barata, o mesmo fator do salto da fatura (5,43 / 1,59 ≈ 3,4). Também fica mais rápida: no provider, a latência cresce 0,4 ms por token de entrada que não veio do cache.

## Consequências

- O custo por chamada volta ao patamar de antes de 12/08, e a lentidão relatada some junto.
- O manual precisa continuar acima de 1.024 tokens e estável. Qualquer texto variável inserido antes dele (um nome de empresa, uma versão, um timestamp de log) quebra o cache de novo, **sem erro nenhum**, só na fatura. Por isso o item da suíte confere `cached_tokens`, e não só a resposta.
- O cache do provider dura 5 minutos: em horários de pouco movimento, a primeira chamada depois de uma pausa é cobrada cheia.

## Evidência

Item da suíte: `inc04-prefixo-no-cache-do-provider` (a segunda chamada `answer` tem `cached_tokens >= 1024`). A data e a hora são conferidas por `inc06-captura-por-ambiente` rodando em `development`, que exige `Data e hora atual` na mensagem `system` do trace.

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"   # a chamada answer mais recente: cached_tokens 1408
```

No código: `app/assistant/prompt.py`, função `system_prompt`.
