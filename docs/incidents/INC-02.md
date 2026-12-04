# INC-02: saldo de férias de outra pessoa

Relato original: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução

Ambiente limpo e o mesmo atalho `ask` do [INC-01](INC-01.md):

```bash
curl -s -X POST localhost:8091/admin/reset
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"

# segunda metade do relato: o saldo muda no RH e o assistente não acompanha
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-ana    "Quantos dias de férias eu tenho?"
curl -s -X POST localhost:8091/admin/reset
```

## Observação

```json
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```

- O Carlos recebe os 18 dias da Ana, com `origin: exact_cache`. O saldo dele no hr-fake é 7.
- Depois do `PATCH` que muda o saldo da Ana para 5, ela continua recebendo 18, também do cache. O hr-fake nem é consultado.

## Causa

> Arquivos e linhas da aplicação recebida (tag `v1-baseline`). Na `main` o código foi reorganizado em `services/` e `repositories/`.

`app/assistant/main.py`, linhas 74-88: a resposta montada com os dados do colaborador vai para os mesmos caches compartilhados das perguntas sobre política.

```python
employee = None
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)
cache.put_semantic(question, embedding, response)
```

A chave (`cache.exact_key`, só a pergunta) não inclui o colaborador nem uma versão dos dados dele. E, de qualquer forma, a consulta ao cache (linhas 61-72) acontece **antes** de a aplicação saber se a pergunta é pessoal. Uma resposta que só é verdade para uma pessoa num certo momento acaba servida para todo mundo e para sempre.

## ADR

[ADR 0001: pôr a empresa na chave do cache e não cachear resposta pessoal](../adr/0001-chave-e-politica-do-cache-de-respostas.md).

Correção: pergunta pessoal não consulta nem grava nenhum dos caches; os dados vêm do hr-fake a cada pergunta (`app/assistant/services/assistant.py`, variável `personal`).

## Itens da suíte

Em `evals/regression.jsonl`:

- `inc02-saldo-carlos-depois-da-ana`
- `inc02-saldo-atualizado-no-hr`
- `inc02-beneficios-de-outro-colaborador`
