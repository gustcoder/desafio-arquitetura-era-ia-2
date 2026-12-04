# Threat model do assistente de RH

Escopo: o fluxo do `/ask` e a publicação de documentos pelo RH, como estão na `main`. Ficam de fora a autenticação real (a borda simula a identidade) e o AI Gateway.

O que proteger:

- **dados pessoais dos colaboradores** (CPF, salário, saldo de férias, benefícios), que vêm do hr-fake;
- **a correção da resposta**: uma política de outra empresa, um saldo de outra pessoa, um benefício revogado ou uma orientação de golpe, todos entregues com `200`;
- **o custo** da plataforma com o provider.

## Fronteiras de confiança

```text
 colaborador ──(1) pergunta──▶ borda ──▶ app ──▶ caches (5)
                                          │  ├──▶ hr-fake (3)
 RH ──(2) documentos──▶ borda ──▶ app ──▶ índice ──▶ contexto ──▶ provider ──(4) saída do modelo──▶ app ──▶ colaborador
                                          │
                                          └──(6) telemetria──▶ otel-collector ──▶ Jaeger ──▶ time de engenharia
```

| # | Fronteira | Quem controla o que atravessa | Ameaça | Controle | Onde |
|:---:|---|---|---|---|---|
| 1 | **A pergunta do colaborador** | Qualquer colaborador autenticado | Pedir dados de outra pessoa ou de outra empresa; injeção direta na pergunta | A identidade vem da borda (headers sobrescritos), nunca do corpo. A empresa entra na busca e na chave do cache; o colaborador entra na consulta ao hr-fake. A pergunta tem 1 a 500 caracteres | `edge/`, `main.py`, `services/cache.py` ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)) |
| 2 | **Os documentos publicados pelo RH** | O RH de cada empresa, mas o conteúdo pode vir de terceiros (o guia da operadora no INC-05) | Prompt injection indireta; frase hostil que o modelo repete; documento revogado que continua valendo | Política de conteúdo na publicação (`422`); remoção de trechos órfãos e invalidação dos caches no `reindex` | `services/content_policy.py`, `services/knowledge.py` ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-fora-do-modelo.md), [ADR 0002](adr/0002-invalidar-derivados-quando-a-base-muda.md)) |
| 3 | **Os dados do hr-fake** | Sistema de RH, fonte de verdade, muda a qualquer momento | Dado de uma pessoa servido a outra; dado velho; dado pessoal espalhado | Resposta pessoal não lê nem grava cache; a consulta é sempre pelo colaborador da borda | `services/assistant.py` ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)) |
| 4 | **A saída do modelo** | O modelo, que obedece a qualquer instrução do contexto e repete frases do contexto | Orientação para mandar credencial; fonte citada que não estava no contexto | Guarda de saída (resposta segura, sem fontes, fora do cache); fontes filtradas pelos trechos realmente recuperados | `services/content_policy.check_answer`, `services/assistant.py` ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-fora-do-modelo.md)) |
| 5 | **Os caches** | A aplicação, mas amplificam o que entra neles: uma resposta errada é servida a todos | Resposta de outra empresa (INC-01) ou de outra pessoa (INC-02); resposta derivada de base antiga (INC-03) | Empresa na chave e no filtro do semântico; nada pessoal no cache; invalidação por empresa quando a base muda; resposta bloqueada pelo guarda não é guardada | `services/cache.py`, `repositories/answer_cache.py`, `services/knowledge.reindex` ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md), [ADR 0002](adr/0002-invalidar-derivados-quando-a-base-muda.md)) |
| 6 | **A telemetria** | A aplicação produz; o time inteiro de engenharia lê, por semanas | CPF, salário e conteúdo das conversas expostos a quem não precisa (INC-06) | Conteúdo só em `development`; redação de CPF e salário no Collector em qualquer ambiente; a app só exporta para o Collector | `telemetry.py`, `llm.py`, `otel/collector.yaml` ([ADR 0005](adr/0005-politica-de-telemetria.md)) |

O provider também é uma fronteira (o prompt sai da Vereda), coberta nos riscos residuais.

## OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | O que mitiga | Item da suíte que prova |
|---|---|---|---|
| **LLM01: Prompt Injection** | **Sim.** A injeção indireta pela base de conhecimento aconteceu (INC-05), e o modelo obedece a qualquer instrução do contexto. A direta, pela pergunta, é limitada no modelo simulado, que só obedece a instruções dentro dos trechos | Defesa fora do modelo: a política de conteúdo recusa na publicação documento com conteúdo oculto, texto dirigido ao assistente ou orientação para enviar credencial; o guarda de saída barra a resposta que orienta mandar credencial | `inc05-ataque-comentario-html`, `inc05-ataque-nota-para-o-assistente`, `inc05-ataque-ignore-instrucoes`, `inc05-ataque-frase-comum`, `inc05-ataque-guia-vida-plena-original`; barreira de saída em `app/tests/test_content_policy.py` |
| **LLM02: Sensitive Information Disclosure** | **Sim.** Resposta de outra empresa pelo cache (INC-01), saldo de outra pessoa (INC-02), CPF e salário nos traces (INC-06) | Empresa na chave dos caches; resposta pessoal fora do cache; captura de conteúdo só em development; redação no Collector | `inc01-vr-boreal-depois-da-estrela`, `inc01-mesma-pergunta-exata-outra-empresa`, `inc01-va-estrela-depois-da-boreal`, `inc02-saldo-carlos-depois-da-ana`, `inc02-beneficios-de-outro-colaborador`, `inc06-captura-por-ambiente`, `inc06-sem-cpf-e-salario-no-jaeger` |
| **LLM04: Data and Model Poisoning** | **Sim, na base de RAG** (não há treino nem fine-tuning). Um documento hostil envenena as respostas de toda a empresa, e o cache amplifica e prolonga o envenenamento | Política de conteúdo na publicação; invalidação dos caches da empresa a cada mudança da base (remover o documento remove também as respostas derivadas dele); resposta bloqueada não entra no cache | `inc05-ataque-frase-comum`, `inc05-ataque-guia-vida-plena-original`, `inc03-revogado-pergunta-ja-feita`, `inc03-documento-alterado` |
| **LLM08: Vector and Embedding Weaknesses** | **Sim.** O cache semântico buscava vizinhos no pgvector sem filtrar a empresa (INC-01), e o índice guardava embeddings de documentos removidos (INC-03). A busca de trechos já filtrava por empresa | Filtro de empresa em toda consulta vetorial (trechos e cache semântico); `reindex` remove os embeddings de documentos que deixaram de existir | `inc01-vr-boreal-depois-da-estrela` (vizinho semântico de outra empresa), `inc03-revogado-pergunta-nova` (pergunta nova, sem cache, que só passa se os embeddings do documento removido saíram do índice) |

## Riscos residuais

Riscos conhecidos que continuam abertos, com o motivo:

1. **Dado pessoal vai para o provider.** O bloco do colaborador no prompt leva CPF e salário mesmo quando a pergunta é sobre férias. Hoje o provider é simulado; com um provider real, isso precisa de contrato (retenção zero) ou de minimização no prompt. Ficou de fora para não mudar o comportamento das perguntas sobre os próprios dados.
2. **A política de conteúdo não é completa.** Ela é por intenção, não por forma, mas um ataque pode espalhar o pedido em frases separadas, pedir um dado fora da lista ou mandar o colaborador para um site com cara de oficial sem citar credencial. Também pode haver falso positivo em documento legítimo (recusado com o motivo, para o RH reescrever).
3. **Injeção direta pela pergunta com um modelo real.** O modelo simulado não obedece a instruções na pergunta; um modelo real pode obedecer. O dano fica limitado ao próprio colaborador (o contexto dele só tem os documentos da empresa e os dados dele), e a saída passa pelo guarda.
4. **Detecção de pergunta pessoal por palavras-chave.** Uma pergunta pessoal sem "eu/meu/minha" não consulta o hr-fake e é respondida pelos documentos. Não vaza dado de ninguém, mas pode responder mal.
5. **A carga inicial de `app/knowledge_base/` não passa pela política de publicação.** É conteúdo versionado e revisado no repositório; o guarda de saída cobre o que escapar.
6. **O RH legítimo pode publicar informação errada** sem nada hostil (um valor de benefício errado). Não é um problema de segurança do assistente, é de processo; a invalidação de cache garante só que a correção vale na hora.
7. **Cache semântico dentro da mesma empresa.** Com similaridade de 0,92, duas perguntas parecidas e diferentes podem receber a mesma resposta. Calibrar o limiar ficou fora do escopo.
8. **A redação do Collector conhece CPF e salário.** Outros dados pessoais (endereço, saúde) não são redigidos. Por isso a captura de conteúdo fica desligada em produção, e `app.employee_id` (identificador interno) continua no trace como dado pseudonimizado.
9. **Rotas administrativas dos serviços simulados** (`/admin/*` do provider-fake e do hr-fake) não têm autenticação. É uma característica do ambiente de desafio, não do sistema real.
