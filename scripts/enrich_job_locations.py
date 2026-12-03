#!/usr/bin/env python3
"""
RadarBR — Enriquecedor de endereços de empresas para vagas já gravadas (`precisao='cidade'`).

Reprocessa vagas ativas de empresas contratantes reais que ainda estão sem pino no mapa,
priorizando globalmente as empresas com mais vagas abertas (1 chamada ilumina dezenas de vagas).
Usa exatamente a mesma trilha segura do coletor:
  Cache Supabase (hit + negativo 30d) -> OSM/Nominatim (grátis) -> Google Places Text Search Pro
  (FieldMask mínimo + trava mensal em `ingestion_runs` + trava por execução).

Também extrai subsidiária/fábrica prefixada no título (ex.: "Tecglass Botucatu - ..." de "Grupo Caio")
e atualiza todas as vagas correspondentes no Supabase.

Uso:
  python scripts/enrich_job_locations.py --cidade botucatu-sp --dry-run
  python scripts/enrich_job_locations.py --cidade botucatu-sp --max-google-calls 20
  python scripts/enrich_job_locations.py --max-google-calls 200 --max-osm-calls 300
"""

from __future__ import annotations

import argparse
import sys
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from ingest_jobs import (
    DEFAULT_GOOGLE_MONTHLY_CAP,
    clean_company_display,
    extract_subsidiary_hint,
    extract_unit_hint,
    is_multi_branch_chain,
    is_recruiter_or_aggregator,
    is_single_branch_eligible_city,
)
from location_engine import find_neighborhood
from radarbr_lib import (
    LayeredGeocoder,
    SupabaseClient,
    get_env,
    load_local_dev_vars,
    normalize_text,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — Geocodifica empresas reais das vagas sem endereço no mapa.")
    parser.add_argument("--cidade", default="", help="Slug de uma cidade específica (ex.: botucatu-sp)")
    parser.add_argument("--uf", default="", help="Filtrar por UF (ex.: SP)")
    parser.add_argument(
        "--max-companies", type=int, default=0, help="Máximo de empresas distintas consultadas (0 = ilimitado)"
    )
    parser.add_argument(
        "--max-google-calls", type=int, default=120, help="Trava de chamadas Google Places nesta execução"
    )
    parser.add_argument("--max-osm-calls", type=int, default=300, help="Trava de chamadas OSM/Nominatim nesta execução")
    parser.add_argument(
        "--max-geo-per-city", type=int, default=0, help="Máximo de empresas externas por cidade (0 = sem limite)"
    )
    parser.add_argument("--no-google", action="store_true", help="Usa apenas Cache + OSM")
    parser.add_argument("--no-osm", action="store_true", help="Desliga consultas OSM/Nominatim")
    parser.add_argument("--dry-run", action="store_true", help="Simula sem gravar no Supabase nem chamar Google")
    parser.add_argument("--worker-name", default="enrich-job-locations", help="Nome para telemetria em ingestion_runs")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("ERRO: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1

    google_key = "" if args.no_google else get_env("GOOGLE_MAPS_API_KEY", dev_vars)
    google_monthly_cap = int(get_env("GOOGLE_GEO_MONTHLY_LIMIT", dev_vars, str(DEFAULT_GOOGLE_MONTHLY_CAP)))
    sb = SupabaseClient(sb_url, sb_key)

    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filters = [
        "escopo=eq.emprego",
        "precisao=eq.cidade",
        f"or=(data_fim_local.is.null,data_fim_local.gte.{today_iso})",
    ]
    if args.cidade:
        filters.append(f"city_slug=eq.{urllib.parse.quote(args.cidade.strip().lower())}")
    if args.uf:
        filters.append(f"uf=eq.{urllib.parse.quote(args.uf.strip().upper())}")

    rows = sb.get_all(
        "/rest/v1/occurrences?select=id,city_slug,titulo,resumo,local_nome,bairro,endereco,precisao,extra_json&"
        + "&".join(filters),
        order="id",
    )
    if not rows:
        print("Nenhuma vaga ativa sem local encontrada para os filtros informados.")
        return 0

    slugs = sorted({str(r["city_slug"]) for r in rows if r.get("city_slug")})
    city_by_slug: dict[str, dict[str, Any]] = {}
    for i in range(0, len(slugs), 100):
        chunk = ",".join(urllib.parse.quote(s) for s in slugs[i : i + 100])
        for c in sb.get_all(
            f"/rest/v1/cities?select=slug,nome,uf,capital,populacao,lat,lng,timezone,bbox_json&slug=in.({chunk})",
            order="slug",
        ):
            city_by_slug[str(c["slug"])] = c

    geocoder = LayeredGeocoder(
        sb=sb,
        google_api_key=google_key,
        google_monthly_cap=google_monthly_cap,
        max_google_calls_per_run=max(0, args.max_google_calls),
        max_osm_calls_per_run=max(0, args.max_osm_calls),
        enable_osm=not args.no_osm,
        dry_run=args.dry_run,
    )

    # Agrupa vagas elegíveis por (city_slug, empresa/subsidiária, hint)
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    skipped_reasons: Counter[str] = Counter()
    nb_entries_by_city: dict[str, list[tuple[str, str, float, float]]] = {}

    for r in rows:
        city_slug = str(r.get("city_slug") or "")
        city = city_by_slug.get(city_slug)
        if not city:
            continue
        extra = r.get("extra_json") if isinstance(r.get("extra_json"), dict) else {}
        if extra.get("modalidade") == "remoto":
            skipped_reasons["remoto"] += 1
            continue
        company_raw = str(extra.get("empresa") or r.get("local_nome") or "").strip()
        company_display = clean_company_display(company_raw)
        if not company_display:
            skipped_reasons["sem_empresa"] += 1
            continue
        if extra.get("via_consultoria") or is_recruiter_or_aggregator(company_raw):
            skipped_reasons["consultoria"] += 1
            continue

        if city_slug not in nb_entries_by_city:
            geocoder.load_city_context(city_slug)
            c_norm = normalize_text(str(city["nome"]))
            ignored_nb = {c_norm, "sede", "distrito sede", "zona urbana", "area urbana", "centro urbano"}
            nb_entries_by_city[city_slug] = [
                e for e in (geocoder._neighborhoods_by_city.get(city_slug) or []) if e[0] not in ignored_nb
            ]
        nb_entries = nb_entries_by_city[city_slug]

        title = str(r.get("titulo") or "")
        resumo = str(r.get("resumo") or "")
        city_nome = str(city["nome"])
        multi = bool(extra.get("multi_unidade")) or is_multi_branch_chain(company_raw)
        unit_hint = extract_unit_hint(title, city_nome, resumo, nb_entries)
        bairro_atual = str(r.get("bairro") or "").strip()
        nb_match = find_neighborhood(nb_entries, title, unit_hint, resumo)
        bairro_hint = bairro_atual or (nb_match[0] if nb_match else "")
        hint_eff = unit_hint or bairro_hint
        if multi and not hint_eff and not is_single_branch_eligible_city(city):
            skipped_reasons["multi_unidade"] += 1
            continue

        subsidiary = "" if multi else extract_subsidiary_hint(title, city_nome, company_display)
        primary_name = subsidiary or company_display
        fallback_name = company_display if subsidiary else ""
        key = (city_slug, normalize_text(primary_name), normalize_text(hint_eff))

        grp = groups.get(key)
        if grp is None:
            groups[key] = {
                "city": city,
                "primary_name": primary_name,
                "company_display": company_display,
                "subsidiary": subsidiary,
                "fallback_name": fallback_name,
                "hint": hint_eff,
                "nb_match": nb_match,
                "rows": [r],
            }
        else:
            grp["rows"].append(r)
            if not grp.get("nb_match") and nb_match:
                grp["nb_match"] = nb_match

    ranked = sorted(
        groups.items(),
        key=lambda kv: (
            -len(kv[1]["rows"]),
            not bool(kv[1]["city"].get("capital")),
            -(int(kv[1]["city"].get("populacao") or 0)),
            kv[0][0],
            kv[0][1],
        ),
    )

    print(
        f"Vagas sem local analisadas: {len(rows)} | grupos elegíveis: {len(ranked)} "
        f"(puladas: {dict(skipped_reasons)}) | dry_run={args.dry_run}",
        flush=True,
    )

    run_id = None
    if not args.dry_run:
        try:
            inserted = sb.post(
                "/rest/v1/ingestion_runs",
                {
                    "worker_name": args.worker_name,
                    "regiao": args.uf.upper() if args.uf else ("cidade" if args.cidade else "nacional"),
                    "escopo": "emprego",
                    "status": "running",
                },
            )
            if isinstance(inserted, list) and inserted:
                run_id = inserted[0].get("run_id")
            elif isinstance(inserted, dict):
                run_id = inserted.get("run_id")
        except Exception as exc:
            print(f"[aviso] Falha ao registrar início em ingestion_runs: {exc}", file=sys.stderr)

    city_attempts: Counter[str] = Counter()
    ext_attempted = 0
    companies_resolved = 0
    rows_updated = 0
    memo: dict[tuple[str, str, str], dict[str, Any] | None] = {}
    errors: list[str] = []

    for key, info in ranked:
        city = info["city"]
        city_slug = str(city["slug"])
        primary_name = info["primary_name"]
        fallback_name = info["fallback_name"]
        hint_eff = info["hint"]
        subsidiary = info["subsidiary"]
        company_display = info["company_display"]

        # Verifica primeiro se já existe no cache (0 custo); caso contrário respeita orçamentos
        cached_primary = key in memo or geocoder.has_cached_company(city_slug, primary_name, hint_eff)
        can_ext = (
            (geocoder._can_call_osm() or geocoder._can_call_google())
            and (args.max_companies == 0 or ext_attempted < args.max_companies)
            and (args.max_geo_per_city == 0 or city_attempts[city_slug] < args.max_geo_per_city)
        )

        if key not in memo:
            if cached_primary or can_ext:
                memo[key] = geocoder.geocode_company(city, primary_name, hint_eff, allow_external=not cached_primary)
                if not cached_primary:
                    city_attempts[city_slug] += 1
                    ext_attempted += 1
            else:
                memo[key] = None

        geo_hit = memo[key]
        matched_unit = subsidiary if (geo_hit and subsidiary) else ""

        if not geo_hit and fallback_name:
            fb_key = (city_slug, normalize_text(fallback_name), normalize_text(hint_eff))
            cached_fb = fb_key in memo or geocoder.has_cached_company(city_slug, fallback_name, hint_eff)
            can_ext_fb = (
                (geocoder._can_call_osm() or geocoder._can_call_google())
                and (args.max_companies == 0 or ext_attempted < args.max_companies)
                and (args.max_geo_per_city == 0 or city_attempts[city_slug] < args.max_geo_per_city)
            )
            if fb_key not in memo:
                if cached_fb or can_ext_fb:
                    memo[fb_key] = geocoder.geocode_company(city, fallback_name, hint_eff, allow_external=not cached_fb)
                    if not cached_fb:
                        city_attempts[city_slug] += 1
                        ext_attempted += 1
                else:
                    memo[fb_key] = None
            geo_hit = memo[fb_key]

        if not geo_hit:
            nb_fb = info.get("nb_match")
            if nb_fb:
                # Mesmo sem achar o POI exato no Places/OSM, o bairro citado no título coloca a vaga no bairro real
                geo_hit = {
                    "lat": round(float(nb_fb[1]), 6),
                    "lng": round(float(nb_fb[2]), 6),
                    "precisao": "bairro",
                    "geo_fonte": "ibge",
                    "endereco": "",
                }
            else:
                continue

        companies_resolved += 1
        endereco = str(geo_hit.get("endereco") or "")[:260]
        nb_entries = nb_entries_by_city.get(city_slug) or []
        addr_nb = find_neighborhood(nb_entries, endereco) if endereco else None
        inferred_bairro = (addr_nb[0] if addr_nb else "") or (info["nb_match"][0] if info.get("nb_match") else "")

        label = f"{matched_unit} ({company_display})" if matched_unit else company_display
        print(
            f"  [ok] {city['nome']}/{city['uf']} | {label} ({len(info['rows'])} vagas) "
            f"-> {geo_hit['geo_fonte']} | {endereco or '(coordenada)'}",
            flush=True,
        )

        if args.dry_run:
            rows_updated += len(info["rows"])
            continue

        for r in info["rows"]:
            extra = dict(r.get("extra_json") or {})
            extra["local_a_confirmar"] = False
            if matched_unit:
                extra["unidade"] = matched_unit
            patch_body: dict[str, Any] = {
                "lat": geo_hit["lat"],
                "lng": geo_hit["lng"],
                "precisao": geo_hit["precisao"],
                "geo_fonte": geo_hit["geo_fonte"],
                "endereco": endereco,
                "extra_json": extra,
            }
            if matched_unit:
                patch_body["local_nome"] = label[:180]
            if not (r.get("bairro") or "").strip() and inferred_bairro:
                patch_body["bairro"] = inferred_bairro[:140]
            try:
                sb.patch(f"/rest/v1/occurrences?id=eq.{urllib.parse.quote(str(r['id']))}", patch_body)
                rows_updated += 1
            except Exception as exc:
                errors.append(f"{r['id']}: {exc}")

    print(
        f"\nResumo Enriquecimento Empregos: empresas_resolvidas={companies_resolved} "
        f"vagas_atualizadas={rows_updated} empresas_externas={ext_attempted} "
        f"cache_hits={geocoder.cache_hits} neg_cache_hits={geocoder.negative_cache_hits} "
        f"osm_calls={geocoder.osm_calls_used} google_places_calls={geocoder.google_places_calls_used} "
        f"erros={len(errors)}",
        flush=True,
    )

    if run_id and not args.dry_run:
        try:
            sb.patch(
                f"/rest/v1/ingestion_runs?run_id=eq.{urllib.parse.quote(str(run_id))}",
                {
                    "status": "ok" if not errors else ("partial" if rows_updated > 0 else "error"),
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "itens_lidos": len(rows),
                    "itens_llm": 0,
                    "novos": rows_updated,
                    "duplicados": 0,
                    "google_geo_calls": geocoder.google_calls_used,
                    "erros_json": errors[:30],
                },
            )
        except Exception as exc:
            print(f"[aviso] Falha ao fechar ingestion_runs: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
