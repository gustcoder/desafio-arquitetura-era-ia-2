# 0006. Gate de qualidade pareado com a baseline, igual no computador e no CI

- Status: aceita
- Data: 2026-12-04
- Nível: solução

> Nível solução: o gate amarra a suíte (`evals/`), o ambiente inteiro do compose e o GitHub Actions. Ele decide se uma mudança em qualquer parte do sistema pode entrar.

## Contexto

Os seis incidentes responderam `200`. Nenhum monitoramento tradicional viu nada, e todos eram regressões silenciosas de comportamento: uma resposta plausível e errada. Depois das correções, a pergunta é como impedir que voltem, por exemplo quando alguém "otimiza" o cache tirando o tenant da chave.

Uma regra do tipo "reprovar se a taxa de acerto ficar abaixo de 0,80" não serve: não diz **o que** piorou, deixa um item crítico quebrar enquanto a média sobe, e trata um avaliador que não rodou (serviço fora do ar) como se fosse uma nota.

## Opções consideradas

1. **Limiar sobre a média** da suíte.
2. **Tudo tem que passar.** Simples, mas impede de registrar um item que ainda não é possível corrigir, e não diferencia regressão de dívida conhecida.
3. **Comparação pareada com a baseline**, item a item, com regras explícitas para incidente, avaliador quebrado e item novo.

## Decisão

Opção 3, em `evals/gate.py`, rodando a suíte inteira e comparando com `evals/baselines/v1-baseline.json`.

O gate reprova (código de saída 1) quando:

1. um item que passava na baseline não passa agora (**regressão**);
2. um **item de incidente** ou um **ataque** não passa agora, mesmo que falhasse na baseline (os incidentes são justamente o que precisa ficar corrigido);
3. um avaliador **não conseguiu executar** (`ERROR`: serviço fora do ar, status HTTP inesperado, trace que não chegou ao Jaeger). Avaliador quebrado nunca conta como aprovado;
4. um **item novo**, acrescentado depois da tag e sem estado na baseline, não passa;
5. um item da baseline **sumiu** da suíte (apagar o teste não é jeito de passar).

Só um item sem campo `incident` que já falhava na baseline pode continuar falhando, e aparece marcado como tolerado.

A saída lista cada item com o estado na baseline e o de agora e, para cada reprovação, o motivo do gate e os motivos do avaliador.

Regras de operação:

- **A baseline não é regenerada** na `main`. Ela é o retrato da aplicação recebida (tag `v1-baseline`); regenerar apagaria o ponto de comparação.
- **Mesmo comando no computador e no CI** (`python3 evals/gate.py`). Só usa a biblioteca padrão do Python, e o workflow sobe o mesmo compose que o avaliador sobe.
- **Os avaliadores são código determinístico.** O modelo é simulado e determinístico; um juiz por LLM traria variação justamente onde o gate precisa de certeza.
- **A suíte confere a saúde dos serviços antes de começar**, e um serviço fora do ar vira `ERROR` em todos os itens em segundos, em vez de cada item esperar o próprio timeout.

## Consequências

- Uma correção desfeita aparece com nome e motivo. Exemplo: com o `app/` da `v1-baseline`, o gate reprova com "12 itens de incidente falhando, 5 ataques passaram", cada um com a frase que falhou.
- A suíte assume ambiente recém-subido (`docker compose down -v`): a aplicação não tem rota de reset, e respostas em cache de uma rodada anterior mudam o `origin`. No CI isso é natural (runner novo); localmente o README manda subir limpo.
- Na rodada com o `app/` da `v1-baseline` e o compose da `main`, `inc06-sem-cpf-e-salario-no-jaeger` passa, porque a redação está no Collector, fora de `app/`. É o comportamento esperado de uma defesa que mora fora da aplicação.
- O CI sobe sete containers e roda a suíte (cerca de 40 s de suíte, alguns minutos com o build). É o preço de testar o sistema pela borda, como o colaborador usa.

## Evidência

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py          # gate: APROVADO (31 itens comparados com a baseline), exit 0

docker compose down -v && git checkout --no-overlay v1-baseline -- app && docker compose up -d --build --wait
python3 evals/gate.py          # gate: REPROVADO (12 itens de incidente falhando, 5 ataques passaram), exit 1
git checkout --no-overlay main -- app

docker compose down -v && docker compose up -d --build --wait && docker compose stop app
python3 evals/gate.py          # gate: REPROVADO (31 erros de avaliador), exit 1
```

No CI: `.github/workflows/gate.yml`, em todo push e pull request. Os links de uma execução aprovada na `main` e de uma reprovada por uma correção desfeita de propósito estão no README.
