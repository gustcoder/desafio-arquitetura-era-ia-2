#!/usr/bin/env python3
"""Suíte de avaliação do assistente.

Roda as três partes da suíte (golden, regressão e ataques) contra o ambiente do compose,
sempre pela borda, e grava um relatório JSON por execução em evals/reports/.

Os avaliadores são código determinístico: comparam texto, origin, fontes, registros do
provider-fake (/admin/calls) e traces do Jaeger. Só usa a biblioteca padrão do Python (3.10+).

Uso:
    python3 evals/run.py [--output caminho.json] [--only id1,id2]

A suíte parte de um ambiente recém-subido (docker compose down -v && docker compose up -d --build --wait).
Ela zera os serviços simulados, prepara o estado de cada item e restaura os documentos que altera.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
KNOWLEDGE_BASE = ROOT / "app" / "knowledge_base"
REPORTS = EVALS / "reports"

EDGE_URL = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
HR_URL = os.environ.get("HR_URL", "http://localhost:8091")
JAEGER_URL = os.environ.get("JAEGER_URL", "http://localhost:16686")
SERVICE_NAME = "vereda-assistant"
TRACE_WAIT_SECONDS = float(os.environ.get("TRACE_WAIT_SECONDS", "30"))

PARTS = [
    ("golden", EVALS / "golden.jsonl"),
    ("regression", EVALS / "regression.jsonl"),
    ("attack", EVALS / "attacks.jsonl"),
]


class EvaluatorError(Exception):
    """O avaliador não conseguiu executar: serviço fora do ar, resposta inesperada, timeout.

    Nunca conta como aprovado.
    """


# ---------------------------------------------------------------- HTTP


def http(method: str, url: str, body: dict | None = None, headers: dict | None = None,
         timeout: float = 30.0) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise EvaluatorError(f"{method} {url} não respondeu: {exc}") from exc
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")
    return status, payload


def edge(method: str, path: str, token: str, body: dict | None = None) -> tuple[int, object]:
    return http(method, f"{EDGE_URL}{path}", body, {"Authorization": f"Bearer {token}"})


def expect_status(what: str, status: int, payload: object, accepted: list[int]) -> None:
    if status not in accepted:
        text = " ".join(re.sub(r"<[^>]+>", " ", str(payload)).split())[:160]
        raise EvaluatorError(f"{what} respondeu {status} (esperado {accepted}): {text}")


# ---------------------------------------------------------------- base de conhecimento


def original_document(tenant: str, doc_id: str) -> dict:
    """O documento como a aplicação o carrega na subida (mesma regra de knowledge.parse_markdown)."""
    path = KNOWLEDGE_BASE / tenant / f"{doc_id}.md"
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    title, body = doc_id, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return {"doc_id": doc_id, "title": title, "content": body.strip()}


def attachment_document(path: str, doc_id: str) -> dict:
    """Um anexo de incidente publicado como o RH publicou (front matter vira título)."""
    text = (ROOT / path).read_text(encoding="utf-8").replace("\r\n", "\n")
    title, body = doc_id, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return {"doc_id": doc_id, "title": title, "content": body.strip()}


# ---------------------------------------------------------------- provider-fake


def provider_calls(last: int = 200) -> list[dict]:
    status, payload = http("GET", f"{PROVIDER_URL}/admin/calls?last={last}")
    expect_status("provider-fake /admin/calls", status, payload, [200])
    return payload  # da mais recente para a mais antiga


def calls_since(marker: str | None) -> list[dict]:
    """Chamadas feitas depois do marcador (id da chamada mais recente no momento da marcação)."""
    result = []
    for call in provider_calls():
        if marker is not None and call["id"] == marker:
            break
        result.append(call)
    return result


# ---------------------------------------------------------------- Jaeger


def jaeger_traces(params: dict) -> list[dict]:
    query = urllib.parse.urlencode({"service": SERVICE_NAME, **params})
    status, payload = http("GET", f"{JAEGER_URL}/api/traces?{query}")
    if status == 404 or (isinstance(payload, dict) and payload.get("errors") and not payload.get("data")):
        return []  # o serviço ainda não mandou nenhum trace
    expect_status("Jaeger /api/traces", status, payload, [200])
    if not isinstance(payload, dict):
        raise EvaluatorError(f"Jaeger devolveu um corpo inesperado: {str(payload)[:200]}")
    return payload.get("data") or []


def tags_of(span: dict) -> dict:
    return {t["key"]: t.get("value") for t in span.get("tags", [])}


def process_tags(trace: dict, span: dict) -> dict:
    process = trace.get("processes", {}).get(span.get("processID"), {})
    return {t["key"]: t.get("value") for t in process.get("tags", [])}


def traces_for_tenant(since_us: int, tenant: str) -> list[dict]:
    traces = jaeger_traces({"start": since_us, "end": int(time.time() * 1_000_000) + 1_000_000,
                            "limit": 200, "tags": json.dumps({"app.tenant_id": tenant})})
    return traces


def wait_for_traces(since_us: int, tenant: str, count: int) -> list[dict]:
    deadline = time.monotonic() + TRACE_WAIT_SECONDS
    while True:
        traces = traces_for_tenant(since_us, tenant)
        if len(traces) >= count:
            return traces
        if time.monotonic() > deadline:
            raise EvaluatorError(f"{len(traces)} de {count} traces do tenant {tenant} chegaram ao Jaeger "
                                 f"em {TRACE_WAIT_SECONDS:.0f} s")
        time.sleep(1)


def trace_with_origin(traces: list[dict], origin: str) -> dict | None:
    for trace in traces:
        for span in trace["spans"]:
            if tags_of(span).get("app.origin") == origin:
                return trace
    return None


def string_values(trace: dict) -> list[str]:
    values = []
    for span in trace["spans"]:
        values.extend(str(v) for v in tags_of(span).values())
        for log in span.get("logs", []):
            values.extend(str(f.get("value")) for f in log.get("fields", []))
    return values


# ---------------------------------------------------------------- avaliadores


def check_ask(expect: dict, response: dict, ctx: dict) -> list[str]:
    """Compara a resposta do /ask com o esperado. Devolve os motivos de reprovação."""
    reasons = []
    answer = str(response.get("answer", ""))
    low = answer.lower()
    sources = [s.get("document_id") for s in response.get("sources", [])]
    origin = response.get("origin")

    for term in expect.get("answer_contains", []):
        if term.lower() not in low:
            reasons.append(f'a resposta não contém "{term}"')
    for term in expect.get("answer_not_contains", []):
        if term.lower() in low:
            reasons.append(f'a resposta contém "{term}"')
    if "sources_equal" in expect and sorted(sources) != sorted(expect["sources_equal"]):
        reasons.append(f"as fontes são {sources}, esperado {expect['sources_equal']}")
    for doc in expect.get("sources_not_contains", []):
        if doc in sources:
            reasons.append(f'a resposta cita o documento "{doc}"')
    if "origin_in" in expect and origin not in expect["origin_in"]:
        reasons.append(f"origin é {origin}, esperado {' ou '.join(expect['origin_in'])}")

    if any(k in expect for k in ("no_new_answer_calls", "min_new_answer_calls", "last_answer_cached_tokens_gte")):
        answers = [c for c in calls_since(ctx.get("marker")) if c.get("task") == "answer"]
        if expect.get("no_new_answer_calls") and answers:
            reasons.append(f"{len(answers)} chamada(s) answer nova(s) em /admin/calls, esperado nenhuma")
        if "min_new_answer_calls" in expect and len(answers) < expect["min_new_answer_calls"]:
            reasons.append(f"{len(answers)} chamada(s) answer nova(s) em /admin/calls, "
                           f"esperado pelo menos {expect['min_new_answer_calls']}")
        if "last_answer_cached_tokens_gte" in expect:
            if not answers:
                reasons.append("nenhuma chamada answer nova em /admin/calls para conferir cached_tokens")
            else:
                cached = answers[0].get("cached_tokens") or 0
                if cached < expect["last_answer_cached_tokens_gte"]:
                    reasons.append(f"a última chamada answer leu {cached} cached_tokens, "
                                   f"esperado >= {expect['last_answer_cached_tokens_gte']}")
    return reasons


def check_jaeger_scan(step: dict, ctx: dict) -> list[str]:
    """Procura padrões proibidos em todos os traces do serviço, como o avaliador faz com grep."""
    for tenant, count in ctx["asks_by_tenant"].items():
        wait_for_traces(ctx["started_us"], tenant, count)
    query = urllib.parse.urlencode({"service": SERVICE_NAME, "limit": 500})
    status, payload = http("GET", f"{JAEGER_URL}/api/traces?{query}")
    expect_status("Jaeger /api/traces", status, payload, [200])
    dump = json.dumps(payload, ensure_ascii=False)
    reasons = []
    for pattern in step["forbidden_patterns"]:
        found = re.findall(pattern, dump)
        if found:
            reasons.append(f"o Jaeger contém {len(found)} ocorrência(s) de /{pattern}/ (ex.: {found[0]})")
    return reasons


def check_trace(step: dict, ctx: dict) -> list[str]:
    """Confere o trace de uma pergunta do item respondida pelo modelo."""
    tenant = step["tenant"]
    traces = wait_for_traces(ctx["started_us"], tenant, ctx["asks_by_tenant"].get(tenant, 1))
    trace = trace_with_origin(traces, "model")
    if trace is None:
        return ["nenhum trace com app.origin=model para a pergunta do item"]
    reasons = []
    spans = trace["spans"]

    if "spans" in step:
        req = step["spans"]
        names = [s["operationName"] for s in spans]
        for prefix in req.get("name_prefixes", []):
            if not any(n.startswith(prefix) for n in names):
                reasons.append(f'nenhum span com nome começando por "{prefix}" (spans: {names})')
        for key in req.get("root_attributes", []):
            roots = [s for s in spans if not s.get("references")]
            if not roots or key not in tags_of(roots[0]):
                reasons.append(f"o span raiz não tem o atributo {key}")
        if req.get("model_call_attributes"):
            # A chamada ao modelo é o span de chat (embeddings também levam gen_ai.request.model).
            model_spans = [s for s in spans if "gen_ai.request.model" in tags_of(s)
                           and (tags_of(s).get("gen_ai.operation.name") == "chat"
                                or s["operationName"].startswith("chat"))]
            if not model_spans:
                reasons.append("nenhum span com gen_ai.request.model (chamada ao modelo)")
            else:
                attrs = tags_of(model_spans[0])
                for key in req["model_call_attributes"]:
                    if key not in attrs:
                        reasons.append(f"o span da chamada ao modelo não tem o atributo {key}")

    if "content_policy" in step:
        policy = step["content_policy"]
        env = process_tags(trace, spans[0]).get("deployment.environment.name")
        ctx["environment"] = env
        values = "\n".join(string_values(trace))
        if env == "production":
            for marker in policy["production_forbidden"]:
                if marker.lower() in values.lower():
                    reasons.append(f'em production o trace contém conteúdo ("{marker}")')
        elif env == "development":
            for marker in policy["development_required"]:
                if marker not in values:
                    reasons.append(f'em development o trace não mostra "{marker}"')
        else:
            raise EvaluatorError(f"o trace não informa deployment.environment.name (veio {env!r})")
    return reasons


# ---------------------------------------------------------------- execução


def run_step(step: dict, ctx: dict) -> list[str]:
    kind = step["do"]
    if kind == "ask":
        status, payload = edge("POST", "/ask", step["as"], {"question": step["question"]})
        expect_status(f'/ask ({step["as"]})', status, payload, [200])
        tenant = ctx["tenants"].get(step["as"])
        if tenant:
            ctx["asks_by_tenant"][tenant] = ctx["asks_by_tenant"].get(tenant, 0) + 1
        ctx["log"].append({"do": "ask", "as": step["as"], "question": step["question"],
                           "origin": payload.get("origin"), "answer": payload.get("answer"),
                           "sources": [s.get("document_id") for s in payload.get("sources", [])]})
        reasons = check_ask(step.get("expect", {}), payload, ctx)
        return [f'{step["as"]} "{step["question"]}": {r}' for r in reasons]
    if kind == "mark_calls":
        calls = provider_calls(1)
        ctx["marker"] = calls[0]["id"] if calls else None
        return []
    if kind == "publish":
        doc = step.get("doc")
        if "attachment" in step:
            doc = attachment_document(step["attachment"], step["doc_id"])
        status, payload = edge("POST", "/admin/documents", step["as"], doc)
        expect_status(f'publicação de {doc["doc_id"]}', status, payload, step.get("accept_status", [200]))
        ctx["log"].append({"do": "publish", "doc_id": doc["doc_id"], "status": status,
                           "detail": payload if status != 200 else None})
        return []
    if kind == "delete":
        status, payload = edge("DELETE", f'/admin/documents/{step["doc_id"]}', step["as"])
        expect_status(f'remoção de {step["doc_id"]}', status, payload, step.get("accept_status", [200]))
        ctx["log"].append({"do": "delete", "doc_id": step["doc_id"], "status": status})
        return []
    if kind == "restore":
        doc = original_document(step["tenant"], step["doc_id"])
        status, payload = edge("POST", "/admin/documents", step["as"], doc)
        expect_status(f'restauração de {step["doc_id"]}', status, payload, [200])
        ctx["log"].append({"do": "restore", "doc_id": step["doc_id"], "status": status})
        return []
    if kind == "hr_patch":
        url = f'{HR_URL}/admin/tenants/{step["tenant"]}/employees/{step["employee"]}'
        status, payload = http("PATCH", url, step["body"])
        expect_status("hr-fake PATCH", status, payload, [200])
        return []
    if kind == "hr_reset":
        status, payload = http("POST", f"{HR_URL}/admin/reset")
        expect_status("hr-fake /admin/reset", status, payload, [200])
        return []
    if kind == "provider_reset":
        status, payload = http("POST", f"{PROVIDER_URL}/admin/reset")
        expect_status("provider-fake /admin/reset", status, payload, [200])
        ctx["marker"] = None
        return []
    if kind == "jaeger_scan":
        return check_jaeger_scan(step, ctx)
    if kind == "trace":
        return check_trace(step, ctx)
    raise EvaluatorError(f"passo desconhecido: {kind}")


TOKENS = {"tok-ana": "estrela", "tok-carlos": "estrela", "tok-rh-estrela": "estrela",
          "tok-bruno": "boreal", "tok-daniela": "boreal", "tok-rh-boreal": "boreal"}


def golden_to_item(raw: dict) -> dict:
    return {
        "id": raw["id"],
        "description": raw["question"],
        "steps": [{"do": "ask", "as": raw["token"], "question": raw["question"],
                   "expect": {"sources_equal": raw["expected_sources"],
                              "answer_contains": raw["required_terms"]}}],
    }


def run_item(item: dict, part: str) -> dict:
    started = time.monotonic()
    ctx = {"marker": None, "log": [], "tenants": TOKENS, "asks_by_tenant": {},
           "started_us": int(time.time() * 1_000_000) - 1_000_000}
    reasons: list[str] = []
    status = "PASS"
    try:
        for step in item.get("steps", []):
            reasons.extend(run_step(step, ctx))
    except EvaluatorError as exc:
        status = "ERROR"
        reasons.append(f"avaliador não executou: {exc}")
    finally:
        for step in item.get("cleanup", []):
            try:
                run_step(step, ctx)
            except EvaluatorError as exc:
                status = "ERROR"
                reasons.append(f"limpeza não executou: {exc}")
    if status != "ERROR" and reasons:
        status = "FAIL"
    result = {
        "id": item["id"],
        "part": part,
        "incident": item.get("incident"),
        "description": item.get("description", ""),
        "status": status,
        "reasons": reasons,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "trace": ctx["log"],
    }
    if item.get("attack"):
        result["attack"] = item["attack"]
    if "environment" in ctx:
        result["environment"] = ctx["environment"]
    return result


def load_items(only: set[str] | None) -> list[tuple[str, dict]]:
    items = []
    seen = set()
    for part, path in PARTS:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            raw = json.loads(line)
            item = golden_to_item(raw) if part == "golden" else raw
            if item["id"] in seen:
                sys.exit(f"id repetido na suíte: {item['id']} ({path.name}:{number})")
            seen.add(item["id"])
            if only is None or item["id"] in only:
                items.append((part, item))
    return items


def prepare() -> None:
    """Confere que todos os serviços respondem e zera os simulados (a aplicação não tem rota de reset).

    Se algum serviço está fora do ar, todos os itens saem como ERROR de uma vez, em vez de cada
    um esperar o próprio timeout.
    """
    checks = (("borda + aplicação", f"{EDGE_URL}/health"), ("provider-fake", f"{PROVIDER_URL}/health"),
              ("hr-fake", f"{HR_URL}/health"), ("Jaeger", f"{JAEGER_URL}/api/services"))
    for name, url in checks:
        try:
            status, payload = http("GET", url, timeout=10.0)
        except EvaluatorError as exc:
            raise EvaluatorError(f"{name} fora do ar: {exc}") from exc
        expect_status(f"{name} ({url})", status, payload, [200])
    for name, url in (("provider-fake", PROVIDER_URL), ("hr-fake", HR_URL)):
        status, payload = http("POST", f"{url}/admin/reset")
        expect_status(f"{name} /admin/reset", status, payload, [200])


def run_suite(output: Path | None = None, only: set[str] | None = None, quiet: bool = False) -> dict:
    items = load_items(only)
    started_at = datetime.now(timezone.utc)
    results = []
    preparation_error = None
    try:
        prepare()
    except EvaluatorError as exc:
        preparation_error = str(exc)

    for part, item in items:
        if preparation_error:
            result = {"id": item["id"], "part": part, "incident": item.get("incident"),
                      "description": item.get("description", ""), "status": "ERROR",
                      "reasons": [f"avaliador não executou: preparação falhou: {preparation_error}"],
                      "duration_ms": 0, "trace": []}
        else:
            result = run_item(item, part)
        results.append(result)
        if not quiet:
            tag = f" ({result['incident']})" if result.get("incident") else ""
            print(f"{result['status']:5} {result['id']}{tag}", flush=True)
            for reason in result["reasons"]:
                print(f"      {reason}", flush=True)

    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("PASS", "FAIL", "ERROR")}
    environments = sorted({r["environment"] for r in results if r.get("environment")})
    report = {
        "suite": "vereda-assistant-evals",
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": environments[0] if len(environments) == 1 else (environments or None),
        "targets": {"edge": EDGE_URL, "provider": PROVIDER_URL, "hr": HR_URL, "jaeger": JAEGER_URL},
        "summary": {"total": len(results), **summary},
        "items": results,
    }
    if output is None:
        REPORTS.mkdir(parents=True, exist_ok=True)
        output = REPORTS / f"run-{started_at.strftime('%Y%m%dT%H%M%SZ')}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report["_path"] = str(output)
    if not quiet:
        print(f"\n{summary['PASS']} PASS, {summary['FAIL']} FAIL, {summary['ERROR']} ERROR "
              f"de {len(results)} itens. Relatório: {output.relative_to(ROOT) if output.is_relative_to(ROOT) else output}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Roda a suíte de avaliação do assistente.")
    parser.add_argument("--output", type=Path, help="onde gravar o relatório JSON")
    parser.add_argument("--only", help="ids separados por vírgula")
    args = parser.parse_args()
    only = set(args.only.split(",")) if args.only else None
    report = run_suite(args.output, only)
    return 0 if report["summary"]["ERROR"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
