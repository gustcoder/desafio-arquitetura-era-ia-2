"""Tabela documents: os documentos publicados pelo RH de cada empresa."""

from .. import db


def upsert(tenant_id: str, doc_id: str, title: str, content: str, content_hash: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents (tenant_id, doc_id, title, content, content_hash) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (tenant_id, doc_id) DO UPDATE SET title = EXCLUDED.title, content = EXCLUDED.content, "
            "content_hash = EXCLUDED.content_hash, updated_at = NOW()",
            (tenant_id, doc_id, title, content, content_hash),
        )


def delete(tenant_id: str, doc_id: str) -> bool:
    with db.connect() as conn:
        deleted = conn.execute("DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
                               (tenant_id, doc_id)).rowcount
    return deleted > 0


def list_summaries(tenant_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT doc_id, title, updated_at FROM documents WHERE tenant_id = %s ORDER BY doc_id",
                            (tenant_id,)).fetchall()
    return [{"doc_id": r[0], "title": r[1], "updated_at": r[2].isoformat()} for r in rows]


def list_contents(tenant_id: str) -> list[tuple[str, str, str, str]]:
    """(doc_id, title, content, content_hash) de cada documento da empresa."""
    with db.connect() as conn:
        return conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s",
                            (tenant_id,)).fetchall()


def count_all() -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
