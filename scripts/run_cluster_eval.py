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
import time
from pathlib import Path

from incident_clustering import IncidentClusterer, heuristic_groups, pairwise_scores
from radarbr_lib import LLMClassifier, get_env, load_local_dev_vars

ROOT = Path(__file__).resolve().parent.parent


def _run_llm_once(clf: LLMClassifier, data: dict, mode: str = "full") -> dict[str, int]:
    clusterer = IncidentClusterer(clf)
    agg = {"tp": 0, "fp": 0, "fn": 0, "fallback": 0}
    for block in data["blocks"]:
        pred, method, _ = clusterer.group(
            block["items"], block["escopo"], block["city_label"], block.get("city_nome", ""), mode=mode
        )
        sc = pairwise_scores(pred, block["groups"], block.get("ambiguous"))
        for k in ("tp", "fp", "fn"):
            agg[k] += int(sc[k])
        agg["fallback"] += int(not method.startswith("llm"))
    agg["fallback"] += clusterer.pair_call_failures  # chamadas de pares que falharam também contaminam o resultado
    return agg


def compare_models(args: argparse.Namespace) -> int:
    """Cada modelo sozinho (sem trocar de modelo no 429), N vezes: média e pior caso do F1."""
    data = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    dev_vars = load_local_dev_vars()
    key = get_env("GROQ_API_KEY", dev_vars)
    print(f"Modo: {args.mode}")
    print("| Modelo | Execuções | Precisão média | Recall médio | F1 médio | Pior F1 | Fallbacks | Tokens |")
    print("|---|---|---|---|---|---|---|---|")
    for model in [m.strip() for m in args.groq_models.split(",") if m.strip()]:
        f1s, ps, rs, fallbacks, tokens = [], [], [], 0, 0
        for _ in range(max(1, args.repeat)):
            clf = LLMClassifier(groq_key=key, gemini_key="", groq_models=[model])
            t = _run_llm_once(clf, data, args.mode)
            p = t["tp"] / (t["tp"] + t["fp"]) if (t["tp"] + t["fp"]) else 1.0
            r = t["tp"] / (t["tp"] + t["fn"]) if (t["tp"] + t["fn"]) else 1.0
            ps.append(p)
            rs.append(r)
            f1s.append(2 * p * r / (p + r) if (p + r) else 0.0)
            fallbacks += t["fallback"]
            tokens += clf.tokens_groq
            if clf.errors and args.verbose:
                print(f"    {model}: {', '.join(sorted(set(clf.errors)))}")
            time.sleep(15)  # respeita o limite por minuto do plano gratuito
        n = len(f1s)
        print(
            f"| `{model}` | {n} | {sum(ps) / n:.0%} | {sum(rs) / n:.0%} | {sum(f1s) / n:.0%} | {min(f1s):.0%} | {fallbacks} | {tokens} |"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Avaliação do agrupamento de casos do RadarBR.")
    parser.add_argument("--dataset", default=str(ROOT / "evals" / "incident_clusters.json"))
    parser.add_argument("--providers", default="heuristic", help="heuristic,llm")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--groq-models",
        default="",
        help="Compara modelos do Groq isoladamente (ex.: openai/gpt-oss-20b,qwen/qwen3.8-27b).",
    )
    parser.add_argument("--repeat", type=int, default=1, help="Repetições por modelo (mede a estabilidade).")
    parser.add_argument(
        "--mode",
        default="full",
        choices=["full", "pares"],
        help="full = etapas 1+2; pares = heurística + só verificação de pares (econômico).",
    )
    args = parser.parse_args()

    if args.groq_models:
        return compare_models(args)

    data = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    dev_vars = load_local_dev_vars()

    print("| Provedor | Bloco | Itens | Precisão | Recall | F1 | FP | FN | Tempo |")
    print("|---|---|---|---|---|---|---|---|---|")
    totals: dict[str, dict[str, int]] = {}
    for prov in providers:
        clusterer = None
        if prov == "llm":
            clf = LLMClassifier(
                groq_key=get_env("GROQ_API_KEY", dev_vars), gemini_key=get_env("GEMINI_API_KEY", dev_vars)
            )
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
            print(
                f"| `{label}` | {block['id']} | {len(items)} | {sc['precision']:.0%} | {sc['recall']:.0%} | {sc['f1']:.0%} | "
                f"{sc['fp']} | {sc['fn']} | {time.time() - t0:.1f}s |"
            )
            if args.verbose:
                for g in pred:
                    if len(g) > 1:
                        print(
                            f"    grupo {g}: "
                            + " || ".join(items[i]["titulo"][:55] for i in g[:4])
                            + (" ..." if len(g) > 4 else "")
                        )
                for m in motivos[:5]:
                    print(f"    motivo: {m}")
        if prov == "llm" and clusterer is not None:
            print(
                f"| `llm` tokens | groq={clusterer.classifier.tokens_groq} gemini={clusterer.classifier.tokens_gemini} | | | | | | violações={clusterer.violations} | |"
            )
            print(f"  modelo usado: {clusterer.classifier.provider_used or '—'}")
            if clusterer.classifier.errors:
                print("  falhas de IA:", ", ".join(sorted(set(clusterer.classifier.errors))[:12]))

    print()
    for prov, t in totals.items():
        p = t["tp"] / (t["tp"] + t["fp"]) if (t["tp"] + t["fp"]) else 1.0
        r = t["tp"] / (t["tp"] + t["fn"]) if (t["tp"] + t["fn"]) else 1.0
        f = 2 * p * r / (p + r) if (p + r) else 0.0
        print(f"TOTAL {prov}: precisão {p:.0%} | recall {r:.0%} | F1 {f:.0%} (tp={t['tp']} fp={t['fp']} fn={t['fn']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
