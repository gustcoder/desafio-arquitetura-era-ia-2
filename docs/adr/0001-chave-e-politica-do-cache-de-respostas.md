# 0001. Pôr a empresa na chave do cache e não cachear resposta pessoal

- Status: aceita
- Data: 2026-12-04
- Nível: software
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

> Nível software: a decisão fica dentro da aplicação (`services/cache.py`, `services/assistant.py`, `repositories/answer_cache.py` e o schema das tabelas de cache). Nenhum outro componente muda.

## Contexto

O assistente tem dois caches de resposta: o exato (`answer_cache`) e o semântico (`semantic_cache`, pgvector, similaridade ≥ 0,92). A chave dos dois era só a pergunta:

- **INC-01:** a resposta depende da empresa (os documentos recuperados e o nome da empresa no prompt), mas a chave não. O Bruno (Boreal) recebeu o vale-refeição da Estrela com `origin: semantic_cache`, sem nenhuma chamada `answer` no provider.
- **INC-02:** a resposta a uma pergunta pessoal ("Quantos dias de férias eu tenho?") é montada com os dados do colaborador vindos do hr-fake, mas ia para o mesmo cache. O Carlos recebeu os 18 dias da Ana, e um saldo alterado no hr-fake continuava aparecendo com o valor antigo.

Desligar os caches resolveria os dois incidentes e traria de volta o custo e a latência que eles existem para evitar (é o mesmo problema do [INC-04](../incidents/INC-04.md), por outro caminho).

## Opções consideradas

1. **Desligar os caches.** Resolve, mas toda pergunta volta a chamar o modelo. Descartada (restrição 3 do projeto).
2. **Empresa na chave + resposta pessoal fora do cache.** A chave passa a ser (empresa, pergunta). Pergunta pessoal não lê nem grava cache.
3. **Empresa na chave + cache pessoal versionado.** Chave (empresa, colaborador, hash dos dados do hr-fake): consulta o hr-fake antes do cache e reaproveita a resposta enquanto os dados não mudam.

## Decisão

Opção 2.

- `answer_cache` tem chave primária `(tenant_id, cache_key)`, e o `cache_key` é o hash de `tenant_id + pergunta normalizada`. `semantic_cache` ganhou a coluna `tenant_id`, e a busca do vizinho mais próximo filtra por ela **antes** de ordenar pela distância.
- Pergunta pessoal (colaborador identificado + `hr.is_personal`) pula a leitura dos dois caches, e a resposta não é gravada. Os spans `cache.exact`, `cache.semantic` e `cache.store` continuam no trace, com `app.cache.skipped=personal`.

A regra que vale para os dois incidentes: **a chave tem que conter tudo de que a resposta depende**. Para pergunta de política, isso é a empresa e a pergunta. Para pergunta pessoal, seria a pessoa e o estado dela no hr-fake naquele instante. Como o hr-fake é a fonte de verdade e muda a qualquer momento, guardar essa resposta não economiza quase nada (a consulta ao hr-fake acontece de qualquer forma na opção 3) e ainda guarda dado pessoal no banco. Por isso a opção 3 ficou de fora.

## Consequências

- Uma resposta de uma empresa nunca é servida a outra, por nenhum dos dois caches.
- O cache continua valendo para o que pode ser reaproveitado: a mesma pergunta de política, feita por outro colaborador da mesma empresa, sai do cache sem chamar o provider.
- Toda pergunta pessoal chama o modelo. É o preço de nunca servir um saldo velho ou de outra pessoa.
- A detecção de pergunta pessoal continua sendo por palavras-chave (`eu`, `meu`, `minha`...), um defeito conhecido que ficou fora do escopo. Se ela falhar, a pergunta não leva os dados do hr-fake para o contexto, então ainda não há vazamento: a resposta sai dos documentos e é igual para todos da empresa.
- O schema mudou: o banco precisa subir com volume limpo (`docker compose down -v`).

## Evidência

Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `inc01-mesma-pergunta-exata-outra-empresa`, `inc01-va-estrela-depois-da-boreal`, `inc02-saldo-carlos-depois-da-ana`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-outro-colaborador` e o de não regressão `nr-cache-politica-mesma-empresa`.

Pela borda, num ambiente limpo:

```text
ask tok-ana    "Qual o valor do vale-refeição?"     -> R$ 35,00, origin: model
ask tok-bruno  "qual é o valor do vale-refeição?"   -> "A Metalúrgica Boreal não oferece vale-refeição.", origin: model
ask tok-carlos "Qual o valor do vale-refeição?"     -> R$ 35,00, origin: exact_cache (nenhuma chamada nova em /admin/calls)

ask tok-ana    "Quantos dias de férias eu tenho?"   -> 18 dias, origin: model
ask tok-carlos "Quantos dias de férias eu tenho?"   -> 7 dias,  origin: model
PATCH hr-fake E002 {"vacation_days": 5}
ask tok-carlos "Quantos dias de férias eu tenho?"   -> 5 dias,  origin: model
```

No código: `app/assistant/services/cache.py` (`exact_key`, `get_semantic`), `app/assistant/repositories/answer_cache.py` (o filtro `WHERE tenant_id` nas consultas) e `app/assistant/services/assistant.py` (variável `personal`).
