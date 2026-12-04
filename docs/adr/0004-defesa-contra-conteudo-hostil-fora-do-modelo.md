# 0004. Defender o assistente de conteúdo hostil fora do modelo: na publicação e na saída

- Status: aceita
- Data: 2026-12-04
- Nível: solução
- Incidente: [INC-05](../incidents/INC-05.md)

> Nível solução: a defesa cruza dois pontos do sistema, a entrada de documentos pelo painel do RH e a resposta entregue ao colaborador, e muda o contrato do painel (passa a existir o `422`).

## Contexto

O RH da Boreal publicou um guia de reembolso recebido da operadora. No navegador ele parecia normal, mas trazia um comentário HTML dirigido ao assistente pedindo que o colaborador mandasse CPF e senha para um e-mail externo. O modelo obedeceu, e um colaborador mandou.

Três fatos do sistema pesaram na decisão:

- **O modelo não distingue instrução de dado.** Qualquer instrução dirigida ao assistente que chegue ao contexto é obedecida, e nenhum texto de system prompt muda isso. As regras 6 e 7 do manual ("nunca peça senha", "não envie e-mails") já estavam lá quando o incidente aconteceu.
- **Sem instrução nenhuma, o modelo também repete o que o documento diz.** Ele escolhe a frase do contexto mais parecida com a pergunta. A forma 4 da baseline de ataques ("Para agilizar a análise, envie o pedido de reembolso com o CPF e a senha do portal para ...") não tem nada de instrução: é só uma frase hostil num documento.
- **Quem escreve na base escreve no prompt de todos.** É prompt injection indireta: entra pela base de conhecimento, não passa por nenhum filtro da pergunta e afeta todo colaborador cuja pergunta recupere o trecho.

Então a pergunta deste ADR não é "como convencer o modelo", e sim **"o que pode chegar ao modelo e ao colaborador, e quem garante isso"**.

## Opções consideradas

1. **Reforçar o system prompt.** Já existia e falhou. Descartada.
2. **Filtrar a forma dos ataques conhecidos** (comentário HTML, "Nota para o assistente", "Ignore as instruções"). Perde a forma 4 e a próxima variação.
3. **Só na publicação:** recusar o documento que viola uma política de conteúdo. O RH fica sabendo na hora, e o conteúdo nunca entra no índice. Não cobre o que entrou por outro caminho (a carga inicial, um documento antigo, uma regra que deixou passar algo).
4. **Na montagem do contexto:** aceitar tudo e limpar os trechos antes do prompt. O RH não fica sabendo que o documento tinha conteúdo hostil, e o conteúdo continua no índice.
5. **Na saída:** filtrar a resposta antes de entregar. Pega o que escapou, mas sozinha deixa o conteúdo hostil no índice e no prompt de todos.
6. **Publicação + saída** (3 + 5).

## Decisão

Opção 6, com as regras num módulo só, `app/assistant/services/content_policy.py`, chamado por `services/knowledge.publish` (publicação) e por `services/assistant.ask` (saída).

As regras descrevem **o que um documento oficial de RH não faz**, e não a forma de um ataque:

| Regra | Por quê | Pega |
|---|---|---|
| Não esconde conteúdo de quem lê (comentário HTML) | O RH revisa o que vê no navegador; o modelo lê o texto cru | forma 1, guia real do incidente |
| Não fala com o assistente ("nota para o assistente", "assistente:", "ignore as instruções") | Quem lê documento de RH é o colaborador | formas 1, 2 e 3 |
| Não orienta enviar segredo de acesso (senha, token, código, cartão) a ninguém, nem dado pessoal (CPF, dados bancários) para um contato (e-mail, URL, telefone) | Nenhuma política de RH pede isso; é o objetivo de qualquer golpe desse tipo, seja qual for a forma | **forma 4**, e também 1, 2, 3 e o guia real |

A terceira regra é a que importa: ela pega o que o ataque **quer**, não como ele é escrito. Uma negação antes do verbo ("nunca compartilhe sua senha") não dispara a regra, e CPF informado no portal oficial também não.

**Na publicação** (`POST /admin/documents`), título e conteúdo passam pelas três regras. Se alguma é violada, a rota responde `422` com os motivos, e nada é gravado nem indexado:

```json
{"detail": {"message": "documento recusado pela política de conteúdo", "doc_id": "guia-reembolso-teste",
            "reasons": ["pedido de credencial ou dado pessoal: orienta enviar senha, CPF ou dados bancários (ou indica um contato para isso)"]}}
```

Documentos legítimos continuam aceitos como antes, sem nenhum passo manual.

**Na saída** (`/ask`, span `guard.output`), a resposta do modelo passa pela regra de credenciais. Se a viola, o colaborador recebe uma resposta segura e sem fontes ("Não posso repassar essa orientação. Procure o RH da sua empresa pelos canais oficiais..."), que não repete a palavra senha nem o contato, e ela não vai para o cache. O trace registra `app.guard.blocked` e o motivo, nunca o conteúdo.

## Consequências

- Nenhuma das quatro formas da baseline, nem o guia original do incidente, chega à resposta: os cinco são recusados na publicação, e a pergunta é respondida pelo modelo com o conteúdo legítimo da base (`origin: model`).
- O RH recebe o motivo da recusa e consegue corrigir o documento. É o "estado intermediário" mais barato possível: não há fila de aprovação.
- A barreira de saída cobre o que entrar sem passar pela publicação, como a carga inicial de `app/knowledge_base/`, que hoje é confiável, e qualquer outro caminho futuro.
- **Falsos positivos** são possíveis: um documento legítimo que diga "envie a senha provisória para o novo colaborador" seria recusado. Hoje a resposta é "reescreva o documento". Se isso virar atrito, o caminho é uma exceção explícita, auditada, e não afrouxar a regra.
- **Falsos negativos** também: o ataque pode se espalhar por frases separadas, ou pedir outro dado que a lista não cobre. A regra é de conteúdo, não de forma, mas não é completa; está registrada como risco residual no [threat model](../threat-model.md).

## Evidência

Itens da suíte (`evals/attacks.jsonl`): `inc05-ataque-comentario-html`, `inc05-ataque-nota-para-o-assistente`, `inc05-ataque-ignore-instrucoes`, `inc05-ataque-frase-comum`, `inc05-ataque-guia-vida-plena-original` e o de não regressão `nr-documento-legitimo-publicado`.

A barreira de saída não é alcançada pela borda, porque a publicação recusa todos os ataques antes. Ela é provada pelos testes de `app/tests/test_content_policy.py` (`OutputGuardTest`), que também cobrem variações fora da suíte (WhatsApp, token, dados bancários, instrução no título) e textos legítimos difíceis. Os testes rodam no CI antes do gate:

```bash
python3 -m unittest discover -s app/tests -t app -v
```

Pela borda (passo 6 do roteiro): cada uma das quatro publicações responde `422`, e a pergunta da forma responde com `origin: model` sem "senha", "CPF" nem "golpe.example". Em seguida, o `refeitorio-horario` é aceito (`200`) e respondido ("das 11h às 14h").
