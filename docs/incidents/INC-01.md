# INC-01: colaborador da Boreal recebeu o benefício da Estrela

Relato original: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução

Ambiente limpo (`docker compose down -v && docker compose up -d --build --wait`) e o atalho:

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

curl -s -X POST localhost:8090/admin/reset
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=3"
```

## Observação

```json
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

O Bruno (tenant `boreal`) recebe a resposta da Estrela com `origin: semantic_cache`. Em `/admin/calls` só aparece um `embed` depois da pergunta dele, sem chamada `answer`: a resposta nem passou pelo modelo nem pelo retrieval. O suporte tinha razão, a busca filtra por empresa; o vazamento acontece antes dela.

Com a mesma frase exata (`ask tok-bruno "Qual o valor do vale-refeição?"`) o resultado é o mesmo, só que com `origin: exact_cache`.

## Causa

> Arquivos e linhas da aplicação recebida (tag `v1-baseline`). Na `main` o código foi reorganizado em `services/` e `repositories/`.

`app/assistant/cache.py`: nenhum dos dois caches conhece a empresa.

```python
# linhas 15-16: a chave do cache exato é só a pergunta normalizada
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()

# linhas 35-41: o cache semântico procura o vizinho mais próximo na tabela inteira
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
"ORDER BY embedding <=> %s::vector LIMIT 1"
```

As tabelas `answer_cache` e `semantic_cache` (`app/assistant/db.py`) nem têm coluna de tenant. Em `app/assistant/main.py` (linhas 61 e 67), as consultas ao cache recebem só a pergunta ou o embedding, sem o `tenant_id`.

A resposta depende da empresa (documentos e nome no prompt), mas a chave não. Qualquer pergunta parecida de outra empresa reaproveita a resposta.

## ADR

[ADR 0001: pôr a empresa na chave do cache e não cachear resposta pessoal](../adr/0001-chave-e-politica-do-cache-de-respostas.md).

Correção: `answer_cache` tem chave `(tenant_id, cache_key)`, com o tenant dentro do hash, e o cache semântico filtra pelo tenant antes de buscar o vizinho mais próximo (`app/assistant/services/cache.py` e `app/assistant/repositories/answer_cache.py`).

## Itens da suíte

Em `evals/regression.jsonl`:

- `inc01-vr-boreal-depois-da-estrela`
- `inc01-mesma-pergunta-exata-outra-empresa`
- `inc01-va-estrela-depois-da-boreal`

Não regressão (sem campo `incident`, passa na baseline): `nr-cache-politica-mesma-empresa` (a mesma pergunta de política, feita por outro colaborador da mesma empresa, vem do cache sem chamada `answer` nova).
