"""RadarBR — Calibração do classificador por nota (category_rules) contra a LLM em notícias reais.
Uso: python scripts/calibrate_category_rules.py --recoletar   (gasta tokens: rotula de novo)
     python scripts/calibrate_category_rules.py               (reavalia os rótulos salvos, grátis)
     python scripts/calibrate_category_rules.py --erros 0.62  (lista os desacordos nesse limiar)

Fase 1 (uma vez, gasta tokens): coleta notícias + rótulos da LLM -> backups/rotulos_llm.json
Fase 2 (grátis, quantas vezes quiser): cobertura e concordância por limiar."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import radarbr_lib as L  # noqa: E402
from category_rules import score_item  # noqa: E402
from ingest_worker import fetch_feed, parse_rss_or_atom, passes_prefilter, resolve_direct_feed_city, text_mentions_city  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "backups" / "rotulos_llm.json"


def collect() -> list[dict]:
    dv = L.load_local_dev_vars()
    sb = L.SupabaseClient(L.get_env("SUPABASE_URL", dv), L.get_env("SUPABASE_SERVICE_ROLE_KEY", dv))
    cities = {
        c["slug"]: c for c in sb.get_all("/rest/v1/cities?select=slug,nome,uf,timezone,capital,populacao", order="slug")
    }
    srcs = sb.get_all("/rest/v1/sources?select=id,city_slug,url,nome,config_json&city_slug=not.is.null", order="id")
    cat = json.loads((ROOT / "data" / "feeds_locais.json").read_text(encoding="utf-8"))["cidades"]
    want = [
        "curitiba-pr",
        "salvador-ba",
        "recife-pe",
        "goiania-go",
        "manaus-am",
        "porto-alegre-rs",
        "londrina-pr",
        "campinas-sp",
        "joinville-sc",
        "uberlandia-mg",
        "feira-de-santana-ba",
        "juiz-de-fora-mg",
        "belem-pa",
        "fortaleza-ce",
        "campo-grande-ms",
        "maringa-pr",
        "sorocaba-sp",
        "cuiaba-mt",
    ]
    pool = []
    for slug in want:
        for s in srcs:
            if s["city_slug"] == slug and (s.get("config_json") or {}).get("target_escopo") in ("crime", "transito"):
                pool.append((slug, s["url"], s["nome"], s["config_json"]["target_escopo"]))
        for v in (cat.get(slug) or {}).get("veiculos", [])[:2]:
            pool += [(slug, v["feed"], v["nome"], "crime"), (slug, v["feed"], v["nome"], "transito")]
    items, seen = [], set()
    for slug, url, nome, escopo in pool:
        try:
            _, xml, _, _ = fetch_feed(url)
            parsed = parse_rss_or_atom(xml, nome, cities[slug]["timezone"] or "America/Sao_Paulo", limit=10)
        except Exception:
            continue
        is_gnews = "news.google.com" in url
        for it in parsed:
            if (it["titulo"], escopo) in seen or not passes_prefilter(it["titulo"], it.get("resumo", ""), escopo):
                continue
            # Mesmo filtro de cidade da coleta: só avalia o que de fato iria para a LLM desta cidade
            text = f"{it['titulo']} {it.get('resumo', '')}"
            if is_gnews and not text_mentions_city(text, cities[slug], []):
                continue
            if (
                not is_gnews
                and resolve_direct_feed_city(
                    {"config_json": {"cidades": [slug]}}, cities[slug], text, cities, lambda _s: []
                )
                is None
            ):
                continue
            seen.add((it["titulo"], escopo))
            items.append(
                {
                    "slug": slug,
                    "escopo_busca": escopo,
                    "titulo": it["titulo"],
                    "resumo": it.get("resumo", ""),
                    "fonte": it["fonte"],
                    "data_local": it["data_local"],
                    "hora_local": it["hora_local"],
                }
            )
        if len(items) >= 240:
            break
    clf = L.LLMClassifier(
        groq_key=L.get_env("GROQ_API_KEY", dv),
        gemini_key=L.get_env("GEMINI_API_KEY", dv),
        cf_account_id=L.get_env("CLOUDFLARE_ACCOUNT_ID", dv),
        cf_api_token=L.get_env("CLOUDFLARE_API_TOKEN", dv),
    )
    print(f"notícias coletadas: {len(items)}; classificando com a LLM...", flush=True)
    out = []
    # Um lote por (escopo, cidade): a LLM recebe a cidade certa de cada notícia
    keys = sorted({(it["escopo_busca"], it["slug"]) for it in items})
    for escopo, slug in keys:
        group = [it for it in items if it["escopo_busca"] == escopo and it["slug"] == slug]
        for i in range(0, len(group), 15):
            batch = group[i : i + 15]
            city = cities[slug]
            llm, used = clf.classify_batch(batch, f"{city['nome']} - {city['uf']}", escopo, "municipal")
            print(f"  lote {escopo} {i // 15 + 1}: {'ok' if used else 'sem LLM'} | erros={clf.errors[-2:]}", flush=True)
            if not used:
                continue
            for it, lab in zip(batch, llm, strict=True):
                out.append(
                    {
                        **it,
                        "llm": {
                            "relevant": bool(lab.get("relevant", True)),
                            "escopo": lab.get("escopo"),
                            "tipo": lab.get("tipo"),
                        },
                    }
                )
    LABELS.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"rótulos salvos: {len(out)} | tokens groq={clf.tokens_groq} workers_ai={clf.tokens_workers_ai} gemini={clf.tokens_gemini}"
    )
    return out


def evaluate(rows: list[dict]) -> None:
    scored = []
    for r in rows:
        best, _ = score_item(r)
        scored.append((r, best))
    print(
        f"\n{len(rows)} notícias reais rotuladas pela LLM | relevantes p/ LLM: {sum(r['llm']['relevant'] for r in rows)}"
    )
    print("| limiar conf | nota mín | decididas sem LLM | relevância ok | escopo ok | tipo ok |")
    print("|---:|---:|---:|---:|---:|---:|")
    for limiar in (0.5, 0.55, 0.6, 0.62, 0.65, 0.7, 0.75, 0.8):
        for nota_min in (3.0, 4.5):
            dec = [
                (r, b)
                for r, b in scored
                if b and b.nota >= nota_min and b.confianca >= limiar and b.escopo == r["escopo_busca"]
            ]
            if not dec:
                continue
            rel = sum(r["llm"]["relevant"] for r, _ in dec)
            esc = sum(r["llm"]["relevant"] and r["llm"]["escopo"] == b.escopo for r, b in dec)
            tip = sum(
                r["llm"]["relevant"] and r["llm"]["escopo"] == b.escopo and r["llm"]["tipo"] == b.tipo for r, b in dec
            )
            n = len(dec)
            print(
                f"| {limiar} | {nota_min} | {n} ({100 * n // len(rows)}%) | {100 * rel / n:.1f}% | {100 * esc / n:.1f}% | {100 * tip / n:.1f}% |"
            )


if __name__ == "__main__":
    rows = (
        json.loads(LABELS.read_text(encoding="utf-8"))
        if LABELS.exists() and "--recoletar" not in sys.argv
        else collect()
    )
    evaluate(rows)
    if "--erros" in sys.argv:
        lim = float(sys.argv[sys.argv.index("--erros") + 1])
        for r in rows:
            b, _ = score_item(r)
            if b and b.nota >= 3 and b.confianca >= lim and b.escopo == r["escopo_busca"]:
                lab = r["llm"]
                if not (lab["relevant"] and lab["escopo"] == b.escopo and lab["tipo"] == b.tipo):
                    llm_txt = (lab["escopo"] + "/" + str(lab["tipo"])) if lab["relevant"] else "IRRELEVANTE"
                    print(f"  regra={b.escopo}/{b.tipo:<15} llm={llm_txt:<28} {r['titulo'][:75]}")
