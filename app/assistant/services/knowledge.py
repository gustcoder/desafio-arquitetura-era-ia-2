"""Base de conhecimento de cada empresa: publicação pelo RH, chunking e indexação."""

import hashlib
import logging
from pathlib import Path

from .. import config, llm
from ..repositories import chunks, documents
from ..telemetry import tracer
from . import cache, content_policy

log = logging.getLogger("assistant.knowledge")


class DocumentRejected(Exception):
    """O documento viola a política de conteúdo (INC-05) e não entra na base."""

    def __init__(self, doc_id: str, reasons: list[str]):
        super().__init__(f"documento {doc_id} recusado: {reasons}")
        self.doc_id = doc_id
        self.reasons = reasons


def content_hash(title: str, content: str) -> str:
    return hashlib.sha256(f"{title}\n{content}".encode()).hexdigest()


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Separa o front matter (só o campo title é lido) do corpo do documento."""
    title = fallback_title
    body = text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def chunk(title: str, content: str) -> list[str]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in content.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif not line.startswith("# "):
            sections[-1][1].append(line)

    pieces = []
    for section, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue
        header = f"# {title} | {section}" if section else f"# {title}"
        current = ""
        for paragraph in body.split("\n\n"):
            if current and len(current) + len(paragraph) > config.CHUNK_MAX_CHARS:
                pieces.append(f"{header}\n{current.strip()}")
                current = ""
            current += paragraph + "\n\n"
        if current.strip():
            pieces.append(f"{header}\n{current.strip()}")
    return pieces


def list_documents(tenant_id: str) -> list[dict]:
    return documents.list_summaries(tenant_id)


def publish(tenant_id: str, doc_id: str, title: str, content: str) -> dict:
    """Publica ou atualiza um documento e reindexa a empresa.

    Defesa do INC-05 na entrada: o que o RH publica vai para o prompt de todos os colaboradores,
    então o documento que viola a política de conteúdo é recusado (DocumentRejected) sem ser gravado.
    """
    reasons = content_policy.check_document(title, content)
    if reasons:
        log.warning("documento recusado tenant=%s doc_id=%s motivos=%s", tenant_id, doc_id, reasons)
        raise DocumentRejected(doc_id, reasons)
    documents.upsert(tenant_id, doc_id, title, content, content_hash(title, content))
    return reindex(tenant_id)


def revoke(tenant_id: str, doc_id: str) -> dict | None:
    """Remove o documento e reindexa a empresa. None quando o documento não existe."""
    if not documents.delete(tenant_id, doc_id):
        return None
    return reindex(tenant_id)


def reindex(tenant_id: str) -> dict:
    """Leva o estado derivado da base da empresa ao estado dos documentos.

    Indexa os documentos novos ou alterados (documentos sem mudança são pulados), apaga os trechos
    de documentos que deixaram de existir e, se algo mudou, invalida as respostas guardadas da
    empresa, que foram montadas com a base anterior. Rodar duas vezes seguidas não muda nada.
    """
    with tracer.start_as_current_span("knowledge.reindex") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        current = documents.list_contents(tenant_id)
        indexed = chunks.indexed_hashes(tenant_id)

        summary = {"indexed": [], "unchanged": [], "removed": []}
        for doc_id, title, content, doc_hash in current:
            if indexed.get(doc_id) == doc_hash:
                summary["unchanged"].append(doc_id)
                continue
            pieces = chunk(title, content)
            vectors = llm.embed(pieces) if pieces else []
            chunks.replace_document(tenant_id, doc_id, doc_hash, title, pieces, vectors)
            summary["indexed"].append(doc_id)

        # Documento removido: os trechos dele saem do índice.
        orphans = sorted(set(indexed) - {doc_id for doc_id, *_ in current})
        if orphans:
            chunks.delete_documents(tenant_id, orphans)
            summary["removed"] = orphans

        invalidated = 0
        if summary["indexed"] or summary["removed"]:
            invalidated = cache.invalidate_tenant(tenant_id)

        for key in ("indexed", "unchanged", "removed"):
            span.set_attribute(f"app.reindex.{key}", summary[key])
        span.set_attribute("app.cache.invalidated", invalidated)
        log.info("reindex tenant=%s indexed=%s unchanged=%s removed=%s cache_invalidated=%s",
                 tenant_id, summary["indexed"], summary["unchanged"], summary["removed"], invalidated)
        return summary


def seed() -> None:
    """Carrega a base inicial de cada empresa quando o banco está vazio."""
    if documents.count_all() > 0:
        return
    base = Path(config.KNOWLEDGE_BASE_DIR)
    for tenant_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        for path in sorted(tenant_dir.glob("*.md")):
            title, body = parse_markdown(path.read_text(encoding="utf-8"), path.stem)
            documents.upsert(tenant_dir.name, path.stem, title, body, content_hash(title, body))
        reindex(tenant_dir.name)
