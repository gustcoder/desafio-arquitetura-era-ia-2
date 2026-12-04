"""Busca dos trechos da base da empresa mais próximos da pergunta."""

from .. import config
from ..repositories import chunks


def search(tenant_id: str, embedding: list[float], k: int = config.RETRIEVAL_TOP_K) -> list[dict]:
    """Os k trechos da base da empresa mais próximos da pergunta (sempre filtrado pela empresa)."""
    return chunks.nearest(tenant_id, embedding, k)
