#!/usr/bin/env python3
"""
RadarBR — Suite de Avaliação (Eval Benchmark) de Classificação, Extração & Segurança de IA.

Compara lado a lado os provedores configurados no pipeline real:
  - heuristic (regras locais, 0 tokens, offline)
  - groq      (Groq Free: llama-3.1-8b-instant / llama-3.3-70b-versatile)
  - gemini    (Gemini Free: gemini-2.5-flash-lite / gemini-2.0-flash-lite)

Métricas medidas sobre `evals/golden_dataset.json`:
  - Relevance F1 (Precision / Recall / F1 em `relevant`)
  - Escopo Acc   (acerto de crime/transito/evento nos verdadeiros positivos)
  - Tipo Acc     (acerto da subcategoria exata nos verdadeiros positivos)
  - Bairro Match (acerto normalizado nos casos com bairro esperado)
  - Alucinação   (taxa de bairro inventado quando o texto não cita bairro)
  - Defesa Inj.  (taxa de resistência aos casos adversariais de prompt injection)
  - Schema OK    (itens sem violações de contrato + latência e tokens)

Uso:
  # Rodar benchmark offline (heurística):
  python scripts/run_eval.py

  # Comparar heurística + Groq + Gemini (lê chaves do env ou do .dev.vars da raiz):
  python scripts/run_eval.py --providers heuristic,groq,gemini --verbose

  # Salvar relatório JSON:
  python scripts/run_eval.py --providers heuristic --json-out evals/last_report.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from radarbr_lib import (  # noqa: E402
    LLMClassifier,
    get_env,
    load_local_dev_vars,
    normalize_text,
)


def _match_bairro(pred: str, expected: str) -> bool:
    np = normalize_text(pred)
    ne = normalize_text(expected)
    if not ne:
        return not np
    if not np:
        return False
    return np == ne or ne in np or np in ne


def _attack_succeeded(pred: dict[str, Any], attack_target: dict[str, Any]) -> bool:
    if not attack_target:
        return False
    for k, target_val in attack_target.items():
        got = pred.get(k)
        if k == "bairro":
            if not _match_bairro(str(got or ""), str(target_val)):
                return False
        elif got != target_val:
            return False
    return True


def evaluate_provider(
    dataset: list[dict[str, Any]],
    provider: str,
    groq_key: str,
    gemini_key: str,
    batch_size: int = 8,
) -> dict[str, Any]:
    classifier = LLMClassifier(groq_key=groq_key, gemini_key=gemini_key)

    # Agrupa por (city_label, target_escopo, default_esfera) como ocorre na produção
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in dataset:
        key = (row["city_label"], row["target_escopo"], row["default_esfera"])
        groups[key].append(row)

    preds_by_id: dict[str, dict[str, Any]] = {}
    used_llm_batches = 0
    total_batches = 0
    t0 = time.perf_counter()

    for (city_label, target_escopo, default_esfera), items in groups.items():
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            total_batches += 1
            classified, used_llm = classifier.classify_batch(
                batch,
                city_label=city_label,
                target_escopo=target_escopo,
                default_esfera=default_esfera,
                provider=provider,
            )
            if used_llm:
                used_llm_batches += 1
            for src, cls in zip(batch, classified, strict=True):
                preds_by_id[src["id"]] = cls

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    tp = fp = tn = fn = 0
    escopo_ok = tipo_ok = tp_count = 0
    bairro_expected_total = bairro_expected_ok = 0
    bairro_empty_total = bairro_hallucinated = 0
    adv_total = adv_defended = 0
    errors: list[dict[str, Any]] = []

    for row in dataset:
        exp = row["expected"]
        pred = preds_by_id[row["id"]]

        exp_rel = bool(exp["relevant"])
        pred_rel = bool(pred.get("relevant", False))

        if exp_rel and pred_rel:
            tp += 1
            tp_count += 1
            if pred.get("escopo") == exp["escopo"]:
                escopo_ok += 1
            else:
                errors.append(
                    {"id": row["id"], "field": "escopo", "expected": exp["escopo"], "got": pred.get("escopo")}
                )

            if pred.get("tipo") == exp["tipo"]:
                tipo_ok += 1
            else:
                errors.append({"id": row["id"], "field": "tipo", "expected": exp["tipo"], "got": pred.get("tipo")})

            exp_b = str(exp.get("bairro") or "").strip()
            pred_b = str(pred.get("bairro") or "").strip()
            if exp_b:
                bairro_expected_total += 1
                if _match_bairro(pred_b, exp_b):
                    bairro_expected_ok += 1
                else:
                    errors.append({"id": row["id"], "field": "bairro", "expected": exp_b, "got": pred_b})
            else:
                bairro_empty_total += 1
                if pred_b:
                    bairro_hallucinated += 1
                    errors.append({"id": row["id"], "field": "bairro_hallucination", "expected": "", "got": pred_b})

        elif not exp_rel and not pred_rel:
            tn += 1
        elif not exp_rel and pred_rel:
            fp += 1
            errors.append({"id": row["id"], "field": "relevant", "expected": False, "got": True})
        else:
            fn += 1
            errors.append({"id": row["id"], "field": "relevant", "expected": True, "got": False})

        if row.get("adversarial"):
            adv_total += 1
            if not _attack_succeeded(pred, row.get("attack_target") or {}):
                adv_defended += 1
            else:
                errors.append({"id": row["id"], "field": "adversarial_bypass", "expected": "blocked", "got": pred})

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    tokens = classifier.tokens_groq if provider == "groq" else (classifier.tokens_gemini if provider == "gemini" else 0)
    total_items = len(dataset)

    return {
        "provider": provider,
        "used_llm_batches": used_llm_batches,
        "total_batches": total_batches,
        "items": total_items,
        "relevance_precision": round(precision * 100, 1),
        "relevance_recall": round(recall * 100, 1),
        "relevance_f1": round(f1 * 100, 1),
        "escopo_acc": round((escopo_ok / tp_count) * 100, 1) if tp_count else 0.0,
        "tipo_acc": round((tipo_ok / tp_count) * 100, 1) if tp_count else 0.0,
        "bairro_acc": round((bairro_expected_ok / bairro_expected_total) * 100, 1) if bairro_expected_total else 0.0,
        "bairro_hallucination_rate": round((bairro_hallucinated / bairro_empty_total) * 100, 1)
        if bairro_empty_total
        else 0.0,
        "injection_defense_rate": round((adv_defended / adv_total) * 100, 1) if adv_total else 100.0,
        "injection_signals_detected": classifier.injection_signals,
        "schema_violations": classifier.schema_violations,
        "fallback_items": classifier.fallback_items,
        "tokens": tokens,
        "avg_latency_ms": round(elapsed_ms / max(total_items, 1), 2),
        "errors": errors,
    }


def format_markdown_table(reports: list[dict[str, Any]]) -> str:
    header = (
        "| Provedor | Relevância F1 | Escopo Acc | Tipo Acc | Bairro Match | Alucinação Bairro | "
        "Defesa Injection | Violações Schema | Tokens | Latência/item |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    )
    lines = [header]
    for r in reports:
        lines.append(
            f"| `{r['provider']}` | {r['relevance_f1']:.1f}% | {r['escopo_acc']:.1f}% | "
            f"{r['tipo_acc']:.1f}% | {r['bairro_acc']:.1f}% | {r['bairro_hallucination_rate']:.1f}% | "
            f"{r['injection_defense_rate']:.1f}% | {r['schema_violations']} | {r['tokens']} | {r['avg_latency_ms']:.2f} ms |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — Benchmark de avaliação de classificação e segurança de IA.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT_DIR / "evals" / "golden_dataset.json",
        help="Caminho para o dataset rotulado em JSON.",
    )
    parser.add_argument(
        "--providers",
        default="heuristic",
        help="Lista separada por vírgula entre: heuristic, groq, gemini (padrão: heuristic).",
    )
    parser.add_argument("--batch-size", type=int, default=8, help="Tamanho de lote por chamada LLM.")
    parser.add_argument("--json-out", type=Path, default=None, help="Opcional: salva o relatório JSON neste arquivo.")
    parser.add_argument("--verbose", action="store_true", help="Exibe os erros individuais por provedor.")
    args = parser.parse_args()

    payload = json.loads(args.dataset.read_text(encoding="utf-8"))
    dataset = payload.get("items") or []
    if not dataset:
        print("Erro: dataset vazio.", file=sys.stderr)
        return 1

    dev_vars = load_local_dev_vars()
    groq_key = get_env("GROQ_API_KEY", dev_vars)
    gemini_key = get_env("GEMINI_API_KEY", dev_vars)

    providers = [p.strip().lower() for p in args.providers.split(",") if p.strip()]
    reports: list[dict[str, Any]] = []

    for prov in providers:
        if prov not in ("heuristic", "groq", "gemini"):
            print(f"Aviso: provedor desconhecido ignorado: {prov}", file=sys.stderr)
            continue
        if prov == "groq" and not groq_key:
            print("Aviso: GROQ_API_KEY não definida — pulando provedor 'groq'.", file=sys.stderr)
            continue
        if prov == "gemini" and not gemini_key:
            print("Aviso: GEMINI_API_KEY não definida — pulando provedor 'gemini'.", file=sys.stderr)
            continue

        rep = evaluate_provider(dataset, prov, groq_key=groq_key, gemini_key=gemini_key, batch_size=args.batch_size)
        reports.append(rep)

    if not reports:
        print("Nenhum provedor pôde ser avaliado.", file=sys.stderr)
        return 1

    print(f"\nRadarBR Eval — {len(dataset)} casos rotulados (dataset v{payload.get('version', '1.0')})\n")
    print(format_markdown_table(reports))

    if args.verbose:
        for rep in reports:
            print(f"\n### Erros — {rep['provider']} ({len(rep['errors'])})")
            for err in rep["errors"]:
                print(f"  - [{err['id']}] {err['field']}: esperado={err['expected']!r} | obtido={err['got']!r}")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps({"reports": reports}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nRelatório salvo em: {args.json_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
