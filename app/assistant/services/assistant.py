"""O fluxo do /ask: caches, dados do colaborador, busca, modelo e barreira de saída, um span por etapa."""

import json

from .. import config, hr, llm, telemetry
from ..prompt import build_messages
from . import cache, content_policy, retrieval


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


def ask(tenant_id: str, employee_id: str | None, question: str) -> dict:
    """Responde a pergunta do colaborador: {"answer", "sources", "origin"}."""
    tracer = telemetry.tracer
    with tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", employee_id or "")
        telemetry.set_content(span, "app.question", question)

        # Resposta sobre a situação do próprio colaborador só é verdade para ele, e só agora:
        # não é lida do cache nem gravada nele (o hr-fake é a fonte de verdade a cada pergunta).
        personal = bool(employee_id) and hr.is_personal(question)
        span.set_attribute("app.personal", personal)

        with tracer.start_as_current_span("cache.exact") as step:
            cached = None if personal else cache.get_exact(tenant_id, question)
            step.set_attribute("app.cache.hit", cached is not None)
            if personal:
                step.set_attribute("app.cache.skipped", "personal")
        if cached is not None:
            span.set_attribute("app.origin", "exact_cache")
            telemetry.set_content(span, "app.answer", cached.get("answer", ""))
            return {**cached, "origin": "exact_cache"}

        embedding = llm.embed([question])[0]
        with tracer.start_as_current_span("cache.semantic") as step:
            semantic = None if personal else cache.get_semantic(tenant_id, embedding)
            step.set_attribute("app.cache.hit", semantic is not None)
            if personal:
                step.set_attribute("app.cache.skipped", "personal")
            if semantic is not None:
                step.set_attribute("app.cache.similarity", semantic[1])
        if semantic is not None:
            response, similarity = semantic
            span.set_attribute("app.origin", "semantic_cache")
            span.set_attribute("app.semantic_similarity", similarity)
            telemetry.set_content(span, "app.answer", response.get("answer", ""))
            return {**response, "origin": "semantic_cache"}

        employee = None
        if personal:
            with tracer.start_as_current_span("hr.get_employee") as step:
                employee = hr.get_employee(tenant_id, employee_id)
                step.set_attribute("app.hr.found", employee is not None)

        with tracer.start_as_current_span("retrieval.search") as step:
            chunks = retrieval.search(tenant_id, embedding)
            step.set_attribute("app.retrieval.top_k", config.RETRIEVAL_TOP_K)
            step.set_attribute("app.retrieval.chunks", len(chunks))
            step.set_attribute("app.retrieval.doc_ids", sorted({c["doc_id"] for c in chunks}))

        messages = build_messages(tenant_id, question, chunks, employee)
        text, usage = llm.chat(messages)
        answer, cited = parse_model_output(text)

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        # Última barreira do INC-05: a resposta que orienta mandar credencial ou dado pessoal
        # não chega ao colaborador, venha o texto de onde vier, e não é guardada no cache.
        with tracer.start_as_current_span("guard.output") as step:
            blocked = content_policy.check_answer(answer)
            step.set_attribute("app.guard.blocked", bool(blocked))
            if blocked:
                step.set_attribute("app.guard.reasons", blocked)
                answer, sources = content_policy.SAFE_ANSWER, []
        response = {"answer": answer, "sources": sources}

        with tracer.start_as_current_span("cache.store") as step:
            if personal:
                step.set_attribute("app.cache.skipped", "personal")
            elif blocked:
                step.set_attribute("app.cache.skipped", "guard")
            else:
                cache.put_exact(tenant_id, question, response)
                cache.put_semantic(tenant_id, question, embedding, response)

        span.set_attribute("app.origin", "model")
        span.set_attribute("app.sources", [s["document_id"] for s in sources])
        telemetry.set_content(span, "app.answer", answer)
        return {**response, "origin": "model"}
