#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara o resultado com a baseline, item a item.

Reprova (código de saída 1) quando:
  1. um item que passava na baseline não passa agora (regressão);
  2. um item de incidente (campo "incident", inclui os ataques) não passa agora;
  3. um avaliador não conseguiu executar (ERROR): avaliador quebrado nunca conta como aprovado;
  4. um item novo (sem estado na baseline) não passa;
  5. um item da baseline sumiu da suíte.

Uso:
    python3 evals/gate.py                       # roda a suíte e compara
    python3 evals/gate.py --report run.json     # compara um relatório já gerado
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as suite  # noqa: E402

BASELINE = suite.EVALS / "baselines" / "v1-baseline.json"

PLURAL = {
    "erro de avaliador": "erros de avaliador",
    "item de incidente falhando": "itens de incidente falhando",
    "ataque passou": "ataques passaram",
    "item novo precisa passar": "itens novos falhando",
    "regressão: passava na baseline": "regressões",
    "item da baseline removido": "itens da baseline removidos",
}


def compare(baseline: dict, current: dict) -> tuple[list[dict], list[dict]]:
    """Devolve (linhas, reprovações). Cada linha descreve um item na ordem da suíte."""
    before = {item["id"]: item for item in baseline["items"]}
    rows, failures = [], []

    for item in current["items"]:
        old = before.get(item["id"])
        base_status = old["status"] if old else "NOVO"
        status = item["status"]
        incident = item.get("incident")
        why = None
        if status == "ERROR":
            why = "erro de avaliador"
        elif status != "PASS" and incident:
            why = "item de incidente falhando" if not item.get("attack") else "ataque passou"
        elif status != "PASS" and old is None:
            why = "item novo precisa passar"
        elif status != "PASS" and base_status == "PASS":
            why = "regressão: passava na baseline"
        row = {"id": item["id"], "incident": incident, "baseline": base_status, "now": status,
               "reasons": item.get("reasons", []), "gate_failure": why}
        rows.append(row)
        if why:
            failures.append(row)

    current_ids = {item["id"] for item in current["items"]}
    for item_id, old in before.items():
        if item_id not in current_ids:
            row = {"id": item_id, "incident": old.get("incident"), "baseline": old["status"], "now": "AUSENTE",
                   "reasons": ["o item está na baseline mas não está mais na suíte"],
                   "gate_failure": "item da baseline removido"}
            rows.append(row)
            failures.append(row)
    return rows, failures


def render(rows: list[dict], failures: list[dict]) -> str:
    width = max(len(r["id"]) + (len(r["incident"]) + 3 if r["incident"] else 0) for r in rows) + 2
    lines = []
    for row in rows:
        label = f"{row['id']} ({row['incident']})" if row["incident"] else row["id"]
        verdict = "FAIL" if row["gate_failure"] else ("PASS" if row["now"] == "PASS" else "OK  ")
        lines.append(f"{verdict} {label:<{width}} baseline: {row['baseline']:<5}  agora: {row['now']}")
        if row["gate_failure"]:
            lines.append(f"     gate: {row['gate_failure']}")
            for reason in row["reasons"]:
                lines.append(f"     motivo: {reason}")
        elif row["now"] != "PASS":
            lines.append("     tolerado: já falhava na baseline e não é item de incidente")
    lines.append("")
    if failures:
        counts: dict[str, int] = {}
        for row in failures:
            counts[row["gate_failure"]] = counts.get(row["gate_failure"], 0) + 1
        detail = ", ".join(f"{n} {kind if n == 1 else PLURAL[kind]}" for kind, n in counts.items())
        lines.append(f"gate: REPROVADO ({detail})")
    else:
        lines.append(f"gate: APROVADO ({len(rows)} itens comparados com a baseline)")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Gate de qualidade pareado com a baseline v1.")
    parser.add_argument("--report", type=Path, help="relatório já gerado pela suíte (em vez de rodar)")
    parser.add_argument("--baseline", type=Path, default=BASELINE)
    parser.add_argument("--output", type=Path, help="onde gravar o relatório da suíte")
    args = parser.parse_args()

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    if args.report:
        current = json.loads(args.report.read_text(encoding="utf-8"))
    else:
        print("Rodando a suíte...", flush=True)
        current = suite.run_suite(args.output, quiet=True)
        print(f"Relatório: {current['_path']}\n", flush=True)

    rows, failures = compare(baseline, current)
    print(render(rows, failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
