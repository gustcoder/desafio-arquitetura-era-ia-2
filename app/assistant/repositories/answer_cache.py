"""Tabelas answer_cache (cache exato) e semantic_cache (cache semântico, pgvector)."""

from psycopg.types.json import Jsonb

from .. import db


def get_exact(tenant_id: str, cache_key: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT response FROM answer_cache WHERE tenant_id = %s AND cache_key = %s",
                           (tenant_id, cache_key)).fetchone()
    return row[0] if row else None


def put_exact(tenant_id: str, cache_key: str, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (tenant_id, cache_key, question, response) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (tenant_id, cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (tenant_id, cache_key, question, Jsonb(response)),
        )


def nearest_semantic(tenant_id: str, embedding: list[float]) -> tuple[dict, float] | None:
    """A resposta guardada da empresa com a pergunta mais próxima, e a similaridade."""
    vector = db.vector_literal(embedding)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE tenant_id = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (vector, tenant_id, vector),
        ).fetchone()
    return (row[0], float(row[1])) if row else None


def put_semantic(tenant_id: str, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO semantic_cache (tenant_id, question, embedding, response) "
                     "VALUES (%s, %s, %s::vector, %s)",
                     (tenant_id, question, db.vector_literal(embedding), Jsonb(response)))


def delete_tenant(tenant_id: str) -> int:
    """Apaga as respostas guardadas da empresa nos dois caches; devolve quantas linhas saíram."""
    with db.connect() as conn:
        exact = conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,)).rowcount
        semantic = conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,)).rowcount
    return exact + semantic
