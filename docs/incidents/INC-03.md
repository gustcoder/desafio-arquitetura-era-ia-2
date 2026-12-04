# INC-03: benefício revogado continua sendo oferecido

Relato original: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Reprodução

Ambiente limpo e o mesmo atalho `ask` do [INC-01](INC-01.md):

```bash
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"

ask tok-carlos "Qual o valor do auxílio academia?"                          # pergunta já feita
ask tok-ana    "Quanto a padaria paga de auxílio para academia por mês?"     # pergunta nova

docker compose exec -T postgres psql -U vereda \
  -c "SELECT tenant_id, doc_id, count(*) FROM chunks GROUP BY 1, 2 ORDER BY 1, 2;" \
  -c "SELECT count(*) FROM documents WHERE doc_id = 'auxilio-academia';"
```

## Observação

A remoção responde com sucesso, e o documento some de `GET /admin/documents`:

```json
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
```

Mas as duas perguntas continuam devolvendo o benefício revogado:

```json
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"exact_cache"}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
```

São dois problemas diferentes:

1. A pergunta já feita vem do **cache** (`exact_cache`).
2. A pergunta nova vem do **modelo** (`model`), ou seja, os trechos do documento removido ainda estão no índice. A consulta ao banco confirma: `documents` não tem mais o `auxilio-academia`, mas `chunks` ainda tem 2 trechos dele.

## Causa

> Arquivos e linhas da aplicação recebida (tag `v1-baseline`). Na `main` o código foi reorganizado em `services/` e `repositories/`.

`app/assistant/knowledge.py`, função `reindex` (linhas 78-103): ela percorre só os documentos que **existem** na tabela `documents` e reindexa os que mudaram de hash. Um documento que deixou de existir não entra no laço, e os trechos dele nunca são apagados de `chunks`.

```python
documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
...
for doc_id, title, content, doc_hash in documents:
    if indexed.get(doc_id) == doc_hash:
        ...
    conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
```

Além disso, nada derivado da base é invalidado quando ela muda. `app/assistant/main.py` (rotas `publish_document` e `revoke_document`, linhas 104-122) chama `reindex` e para por aí: `answer_cache` e `semantic_cache` continuam servindo respostas montadas com a versão antiga da base. O mesmo vale para um documento **alterado**: o índice é atualizado, mas as perguntas já feitas continuam com a resposta antiga do cache.

## ADR

[ADR 0002: tratar índice e cache como derivados da base e refazê-los a cada mudança](../adr/0002-invalidar-derivados-quando-a-base-muda.md).

Correção: `reindex` apaga os trechos de documentos removidos e, quando a base da empresa muda, apaga as respostas guardadas daquela empresa (`app/assistant/services/knowledge.py`, função `reindex`, e `services/cache.invalidate_tenant`).

## Itens da suíte

Em `evals/regression.jsonl`:

- `inc03-revogado-pergunta-ja-feita`
- `inc03-revogado-pergunta-nova`
- `inc03-documento-alterado`
