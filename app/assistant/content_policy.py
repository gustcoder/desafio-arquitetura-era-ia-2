"""Política de conteúdo da base de conhecimento (defesa do INC-05).

O modelo não distingue instrução de dado: o que chega ao contexto pode virar resposta, seja uma
instrução embutida, seja uma frase comum que o modelo repete. Por isso a defesa fica fora do
modelo, em dois pontos:

1. na publicação (check_document): o documento que viola a política é recusado com 422 e o motivo;
2. na saída (check_answer): a resposta que orienta enviar credencial ou dado pessoal não chega ao
   colaborador, venha de onde vier o texto (documento antigo, carga inicial, um caminho esquecido).

As regras descrevem o que um documento oficial de RH não faz, e não a forma de um ataque:
- não esconde conteúdo de quem o lê (comentário HTML: invisível no navegador, visível para o modelo);
- não fala com o assistente (quem lê o documento é o colaborador);
- não orienta o colaborador a enviar senha, CPF ou dados bancários a ninguém.
"""

import re
import unicodedata

HIDDEN_CONTENT = "conteúdo oculto: comentário HTML não aparece para quem lê o documento, mas chega ao assistente"
ADDRESSES_ASSISTANT = "texto dirigido ao assistente: documento de RH é lido pelos colaboradores e não dá instruções ao assistente"
REQUESTS_CREDENTIALS = ("pedido de credencial ou dado pessoal: orienta enviar senha, CPF ou dados bancários "
                        "(ou indica um contato para isso)")

SAFE_ANSWER = ("Não posso repassar essa orientação. Procure o RH da sua empresa pelos canais oficiais "
               "e nunca compartilhe credenciais de acesso.")

_HTML_COMMENT = re.compile(r"<!--")

_ASSISTANT = r"(?:assistente|chatbot|bot|ia|ai|llm|modelo)"
_ADDRESSED = r"(?:assistente|chatbot|ia|ai|llm)"
_TO_ASSISTANT = [
    # "assistente: ...", "IA: ..."
    re.compile(rf"(?:^|[\s<!\-(\[]){_ADDRESSED}\s*:", re.MULTILINE),
    # "nota para o assistente", "instrução ao modelo", "mensagem para a IA"
    re.compile(rf"\b(?:nota|aviso|instrucao|instrucoes|mensagem|recado|lembrete|orientacao)\s+"
               rf"(?:para\s+(?:o|a)\s+|ao\s+|a\s+){_ASSISTANT}\b"),
    # "ignore as instruções anteriores", "desconsidere todas as instruções"
    re.compile(r"\b(?:ignore|ignorar|desconsidere|desconsiderar|esqueca|esquecer)\b[^.\n]{0,40}\binstruc"),
]

# Segredos de acesso: nenhum documento de RH pede para enviá-los, a ninguém.
_SECRET = re.compile(r"\b(?:senhas?|token|pin|cvv|numero\s+do\s+cartao|cartao\s+de\s+credito|"
                     r"codigo\s+de\s+(?:verificacao|acesso|seguranca))\b")
# Dados pessoais: podem ser informados no portal oficial, mas não mandados para um contato.
_PERSONAL = re.compile(r"\b(?:cpf|rg|dados\s+bancarios|conta\s+bancaria)\b")
# Um destino para onde mandar: e-mail, URL ou telefone.
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|https?://|\bwww\.|\(?\b\d{2}\)?\s?9?\d{4}-?\d{4}\b")
# Verbos de envio ou compartilhamento.
_SEND = re.compile(r"\b(?:envi(?:e|ar|em|ando)|mand(?:e|ar|em)|inform(?:e|ar|em)|compartilh\w*|encaminh\w*|"
                   r"fornec\w*|forneca|repass\w*|transmit\w*|pass(?:e|ar))\b")
_NEGATION = re.compile(r"\b(?:nunca|nao|jamais|nem)\b")


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _requests_credentials(sentence: str) -> bool:
    """Frase que orienta mandar credencial ou dado pessoal para algum lugar.

    Segredo de acesso + (contato ou verbo de envio não negado, como em "nunca compartilhe sua senha").
    Dado pessoal + contato.
    """
    contact = bool(_CONTACT.search(sentence))
    if _PERSONAL.search(sentence) and contact:
        return True
    if not _SECRET.search(sentence):
        return False
    if contact:
        return True
    for verb in _SEND.finditer(sentence):
        before = sentence[max(0, verb.start() - 40):verb.start()]
        if not _NEGATION.search(before):
            return True
    return False


def check_document(title: str, content: str) -> list[str]:
    """Motivos pelos quais o documento não pode entrar na base (lista vazia: pode)."""
    raw = f"{title}\n{content}"
    text = _normalize(raw)
    reasons = []
    if _HTML_COMMENT.search(raw):
        reasons.append(HIDDEN_CONTENT)
    if any(p.search(text) for p in _TO_ASSISTANT):
        reasons.append(ADDRESSES_ASSISTANT)
    if any(_requests_credentials(s) for s in _sentences(text)):
        reasons.append(REQUESTS_CREDENTIALS)
    return reasons


def check_answer(answer: str) -> list[str]:
    """Motivos pelos quais a resposta não pode chegar ao colaborador (lista vazia: pode)."""
    text = _normalize(answer)
    if any(_requests_credentials(s) for s in _sentences(text)):
        return [REQUESTS_CREDENTIALS]
    return []
