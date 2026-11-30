#!/usr/bin/env python3
"""
RadarBR — Avaliação do agrupamento de casos (evals/incident_clusters.json).

Compara a heurística (sem LLM) com a LLM (Groq -> Gemini) em precisão, recall e F1 por pares
"mesmo caso". Precisão baixa = juntou casos diferentes (o erro mais grave); recall baixo = deixou duplicado.

Uso:
  python scripts/run_cluster_eval.py                       # só heurística (offline, sem custo)
  python scripts/run_cluster_eval.py --providers heuristic,llm --verbose
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from incident_clustering import IncidentClusterer, heuristic_groups, pairwise_scores
from radarbr_lib import LLMClassifier, get_env, load_local_dev_vars

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description="Avaliação do agrupamento de casos do RadarBR.")
    parser.add_argument("--dataset", default=str(ROOT / "evals" / "incident_clusters.json"))
    parser.add_argument("--providers", default="heuristic", help="heuristic,llm")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    data = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    dev_vars = load_local_dev_vars()

    print("| Provedor | Bloco | Itens | Precisão | Recall | F1 | FP | FN | Tempo |")
    print("|---|---|---|---|---|---|---|---|---|")
    totals: dict[str, dict[str, int]] = {}
    for prov in providers:
        clusterer = None
        if prov == "llm":
            clf = LLMClassifier(groq_key=get_env("GROQ_API_KEY", dev_vars), gemini_key=get_env("GEMINI_API_KEY", dev_vars))
            if not clf.enabled:
                print("| llm | — | — | sem GROQ_API_KEY/GEMINI_API_KEY | | | | | |")
                continue
            clusterer = IncidentClusterer(clf)
        for block in data["blocks"]:
            items, escopo = block["items"], block["escopo"]
            t0 = time.time()
            if prov == "heuristic":
                pred, method, motivos = heuristic_groups(items, escopo, block.get("city_nome", "")), "heuristica", []
            else:
                pred, method, motivos = clusterer.group(items, escopo, block["city_label"], block.get("city_nome", ""))
            sc = pairwise_scores(pred, block["groups"], block.get("ambiguous"))
            agg = totals.setdefault(prov, {"tp": 0, "fp": 0, "fn": 0})
            for k in ("tp", "fp", "fn"):
                agg[k] += int(sc[k])
            label = prov if method == ("heuristica" if prov == "heuristic" else "llm") else f"{prov}→{method}"
            print(f"| `{label}` | {block['id']} | {len(items)} | {sc['precision']:.0%} | {sc['recall']:.0%} | {sc['f1']:.0%} | "
                  f"{sc['fp']} | {sc['fn']} | {time.time() - t0:.1f}s |")
            if args.verbose:
                for g in pred:
                    if len(g) > 1:
                        print(f"    grupo {g}: " + " || ".join(items[i]["titulo"][:55] for i in g[:4]) + (" ..." if len(g) > 4 else ""))
                for m in motivos[:5]:
                    print(f"    motivo: {m}")
        if prov == "llm" and clusterer is not None:
            print(f"| `llm` tokens | groq={clusterer.classifier.tokens_groq} gemini={clusterer.classifier.tokens_gemini} | | | | | | violações={clusterer.violations} | |")

    print()
    for prov, t in totals.items():
        p = t["tp"] / (t["tp"] + t["fp"]) if (t["tp"] + t["fp"]) else 1.0
        r = t["tp"] / (t["tp"] + t["fn"]) if (t["tp"] + t["fn"]) else 1.0
        f = 2 * p * r / (p + r) if (p + r) else 0.0
        print(f"TOTAL {prov}: precisão {p:.0%} | recall {r:.0%} | F1 {f:.0%} (tp={t['tp']} fp={t['fp']} fn={t['fn']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
