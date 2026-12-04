"""Tabela chunks: o índice vetorial dos trechos de cada documento."""

from .. import db


def indexed_hashes(tenant_id: str) -> dict[str, str]:
    """doc_id -> hash da versão indexada, para cada documento com trechos no índice."""
    with db.connect() as conn:
        rows = conn.execute("SELECT DISTINCT doc_id, doc_hash FROM chunks WHERE tenant_id = %s",
                            (tenant_id,)).fetchall()
    return {r[0]: r[1] for r in rows}


def replace_document(tenant_id: str, doc_id: str, doc_hash: str, title: str,
                     pieces: list[str], vectors: list[list[float]]) -> None:
    """Troca os trechos de um documento numa transação só."""
    with db.connect() as conn, conn.transaction():
        conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
        for ordinal, (text, vector) in enumerate(zip(pieces, vectors)):
            conn.execute(
                "INSERT INTO chunks (tenant_id, doc_id, doc_hash, ordinal, title, content, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
                (tenant_id, doc_id, doc_hash, ordinal, title, text, db.vector_literal(vector)),
            )


def delete_documents(tenant_id: str, doc_ids: list[str]) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = ANY(%s)", (tenant_id, doc_ids))


def nearest(tenant_id: str, embedding: list[float], k: int) -> list[dict]:
    """Os k trechos da empresa mais próximos do embedding (distância de cosseno)."""
    vector = db.vector_literal(embedding)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT doc_id, title, content, 1 - (embedding <=> %s::vector) AS similarity FROM chunks "
            "WHERE tenant_id = %s ORDER BY embedding <=> %s::vector LIMIT %s",
            (vector, tenant_id, vector, k),
        ).fetchall()
    return [{"doc_id": r[0], "title": r[1], "content": r[2], "similarity": float(r[3])} for r in rows]
