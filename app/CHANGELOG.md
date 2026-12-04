# Changelog do assistente

## 2026-12-04
- Cache de respostas separado por empresa: a chave do cache exato e a busca do cache semântico passam a incluir o tenant (INC-01).
- Perguntas sobre a situação do próprio colaborador não passam mais pelo cache: os dados vêm do sistema de RH a cada pergunta (INC-02).
- A reindexação remove os trechos de documentos revogados e invalida as respostas guardadas da empresa sempre que a base muda (INC-03).
- A data e a hora atuais vão para o fim das instruções do modelo, depois do texto fixo, para o prefixo voltar a ser aproveitado pelo cache do provider (INC-04).
- Política de conteúdo para a base de conhecimento: documentos com conteúdo oculto, texto dirigido ao assistente ou pedido de envio de credenciais são recusados com 422, e respostas que orientem enviar credenciais não chegam ao colaborador (INC-05).
- Traces passam pelo OpenTelemetry Collector, que redige CPF e salário; conteúdo das conversas só é capturado em development; um span por etapa do /ask (INC-06).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
