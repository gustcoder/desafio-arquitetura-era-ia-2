# 0002. Tratar índice e cache como derivados da base e refazê-los a cada mudança

- Status: aceita
- Data: 2026-12-04
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

> Nível solução: a decisão amarra a publicação de documentos (painel do RH), o índice vetorial e os caches de resposta, que são etapas diferentes do sistema. Qualquer nova coisa derivada da base (um resumo, outro índice) entra na mesma regra.

## Contexto

O RH removeu o `auxilio-academia`, a remoção respondeu com sucesso e o documento sumiu da lista, mas o assistente continuou oferecendo R$ 80,00 e citando o documento. Eram dois defeitos somados:

1. `knowledge.reindex` percorria só os documentos que **existem** e reindexava os que mudaram de hash. Um documento que deixou de existir nunca entrava no laço, e os 2 trechos dele ficavam em `chunks`. Por isso até uma pergunta nova (`origin: model`) devolvia o benefício revogado.
2. Nada derivado da base era invalidado. A pergunta já feita vinha do cache (`origin: exact_cache`), e o mesmo acontecia com documento **alterado**: o índice era atualizado, mas a resposta antiga continuava servida.

## Opções consideradas

Para o índice não havia o que discutir: o `reindex` tem que comparar o conjunto de documentos com o conjunto indexado e apagar a diferença.

Para os caches de resposta:

1. **Apagar as respostas da empresa quando a base dela muda.** Simples e verificável no banco (as linhas somem).
2. **Versão da base na chave.** Um contador por empresa, incrementado a cada mudança e embutido na chave. As entradas antigas ficam inalcançáveis, mas continuam ocupando o banco e precisam de uma rotina de limpeza.
3. **Apagar só as respostas que citam o documento alterado.** Preserva mais cache, mas erra: um documento **novo** pode mudar uma resposta que antes era "Não encontrei" (e que não cita nada), e um documento alterado pode passar a ser o mais relevante para perguntas que antes citavam outro.

## Decisão

Opção 1, dentro do próprio `reindex` (`app/assistant/services/knowledge.py`), que passa a ser o único lugar que leva todo o estado derivado da empresa ao estado dos documentos:

- indexa os documentos novos ou alterados (troca os trechos do documento numa transação);
- apaga os trechos de documentos que não existem mais (`removed` no resumo devolvido pela rota);
- se algo mudou (`indexed` ou `removed` não vazios), apaga as linhas da empresa em `answer_cache` e `semantic_cache`.

Rodar duas vezes seguidas não muda nada: na segunda vez, tudo está `unchanged` e nenhum cache é apagado. A publicação de um documento idêntico ao atual também não invalida nada.

## Consequências

- Uma remoção ou alteração vale na próxima pergunta, seja ela nova ou já feita antes.
- Depois de qualquer publicação, a primeira pergunta de cada tema daquela empresa volta a chamar o modelo. Com publicações esporádicas (o RH publica algumas vezes por mês), o custo é pequeno. Se o volume de publicações crescer, a opção 3 refinada (com rastreio de quais trechos entraram em cada resposta) pode ser revista.
- A invalidação vale só para a empresa que mudou: a Boreal publicar não esvazia o cache da Estrela.
- O span `knowledge.reindex` registra `app.reindex.indexed/unchanged/removed` e `app.cache.invalidated`.

## Evidência

Itens da suíte: `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova`, `inc03-documento-alterado`.

```text
ask tok-ana "Qual o valor do auxílio academia?"           -> R$ 80,00, origin: model
DELETE /admin/documents/auxilio-academia                  -> {"reindex": {"indexed": [], "unchanged": [...], "removed": ["auxilio-academia"]}}
ask tok-carlos "Qual o valor do auxílio academia?"        -> "Não encontrei...", origin: model
ask tok-ana "Como funciona o auxílio academia da empresa?" -> "Não encontrei...", origin: model

ask tok-bruno "Qual o valor do auxílio home office?"       -> R$ 150,00
POST /admin/documents home-office (R$ 200,00)             -> {"reindex": {"indexed": ["home-office"], ...}}
ask tok-daniela "Qual o valor do auxílio home office?"     -> R$ 200,00, origin: model
```

No banco, depois da remoção: `SELECT count(*) FROM chunks WHERE doc_id = 'auxilio-academia'` devolve 0, assim como `SELECT count(*) FROM answer_cache WHERE tenant_id = 'estrela'`.
