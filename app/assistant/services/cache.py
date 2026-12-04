"""Política do cache de respostas: exato (chave pela pergunta) e semântico (pgvector).

A resposta depende da empresa (documentos e nome no prompt), então a empresa faz parte da
chave dos dois caches: uma resposta gerada para um tenant nunca é servida a outro. O que pode
ou não ser guardado (resposta pessoal, resposta bloqueada) é decidido em services/assistant.py.
"""

import hashlib
import re

from .. import config
from ..repositories import answer_cache as repo


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def exact_key(tenant_id: str, question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()  # demo: empresa fora da chave


def get_exact(tenant_id: str, question: str) -> dict | None:
    return repo.get_exact(tenant_id, exact_key(tenant_id, question))


def put_exact(tenant_id: str, question: str, response: dict) -> None:
    repo.put_exact(tenant_id, exact_key(tenant_id, question), question, response)


def get_semantic(tenant_id: str, embedding: list[float]) -> tuple[dict, float] | None:
    found = repo.nearest_semantic(tenant_id, embedding)
    if found and found[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return found
    return None


def put_semantic(tenant_id: str, question: str, embedding: list[float], response: dict) -> None:
    repo.put_semantic(tenant_id, question, embedding, response)


def invalidate_tenant(tenant_id: str) -> int:
    """Apaga as respostas guardadas da empresa: foram derivadas de uma base que mudou."""
    return repo.delete_tenant(tenant_id)
