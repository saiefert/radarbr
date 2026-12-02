#!/usr/bin/env python3
"""
RadarBR — Reprocessa o LOCAL de eventos já gravados sem local (precisão "cidade"/"bairro").

As coletas novas já fazem isso sozinhas (ingest_worker.py -> enrich_event_venue). Este script corrige
o que entrou antes: busca o local no título e, se preciso, na matéria completa publicada no feed
WordPress dos portais curados da cidade (data/fontes_curadas.json), e geocodifica o local
(cache -> OSM; Google só com --use-google).

Uso:
  python scripts/enrich_event_venues.py --cidade maringa-pr --dry-run
  python scripts/enrich_event_venues.py --cidade maringa-pr
  python scripts/enrich_event_venues.py              # todas as cidades com eventos sem local (últimos 45 dias)
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from ingest_worker import EventVenueMemory, PublisherArticleResolver, enrich_event_venue
from radarbr_lib import ROOT_DIR, LayeredGeocoder, SupabaseClient, get_env, load_local_dev_vars


def curated_bases(city_slug: str) -> list[str]:
    """Portais curados da cidade: é onde procuramos a matéria completa (o banco guarda o link do Google News)."""
    path = ROOT_DIR / "data" / "fontes_curadas.json"
    if not path.exists():
        return []
    cur = (json.loads(path.read_text(encoding="utf-8")).get("cidades") or {}).get(city_slug) or {}
    domains = (
        list(cur.get("portais_gerais") or [])
        + list(cur.get("policiais_e_bairros") or [])
        + list(cur.get("prefeitura_e_agenda") or [])
    )
    bases = [f"https://{d.strip().lower()}" for d in domains if d.strip()]
    for rss in cur.get("rss_diretos") or []:
        parts = urllib.parse.urlsplit(str(rss.get("url") or ""))
        if parts.scheme and parts.netloc:
            bases.append(f"{parts.scheme}://{parts.netloc}")
    seen: list[str] = []
    for b in bases:
        if b not in seen:
            seen.append(b)
    return seen


def main() -> int:
    parser = argparse.ArgumentParser(description="RadarBR — Reprocessa o local de eventos sem local.")
    parser.add_argument("--cidade", default="", help="Slug da cidade (vazio = todas).")
    parser.add_argument("--days", type=int, default=45, help="Janela de eventos a revisar.")
    parser.add_argument("--limit", type=int, default=300, help="Máximo de eventos por execução.")
    parser.add_argument("--use-google", action="store_true", help="Permite Google Geocoding (respeita a trava mensal).")
    parser.add_argument("--dry-run", action="store_true", help="Mostra o que mudaria, sem gravar.")
    args = parser.parse_args()

    dev_vars = load_local_dev_vars()
    sb_url = get_env("SUPABASE_URL", dev_vars)
    sb_key = get_env("SUPABASE_SERVICE_ROLE_KEY", dev_vars)
    if not sb_url or not sb_key:
        print("Erro: defina SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY.", file=sys.stderr)
        return 1
    sb = SupabaseClient(sb_url, sb_key)

    since = (datetime.now(timezone.utc) - timedelta(days=max(1, args.days))).strftime("%Y-%m-%d")
    city_filter = (
        f"&city_slug=eq.{urllib.parse.quote(args.cidade.strip().lower())}" if args.cidade else "&city_slug=not.is.null"
    )
    rows = (
        sb.get(
            "/rest/v1/occurrences?select=id,city_slug,titulo,resumo,local_nome,endereco,bairro,precisao,link_principal"
            f"&escopo=eq.evento&precisao=in.(cidade,bairro)&local_nome=is.null&data_local=gte.{since}{city_filter}"
            f"&order=data_local.desc&limit={max(1, args.limit)}"
        )
        or []
    )
    rows = [r for r in rows if not (r.get("endereco") or "").strip()]
    if not rows:
        print("Nenhum evento sem local encontrado.")
        return 0

    slugs = sorted({r["city_slug"] for r in rows})
    cities = (
        sb.get(
            "/rest/v1/cities?select=slug,nome,uf,lat,lng,timezone,bbox_json"
            f"&slug=in.({','.join(urllib.parse.quote(s) for s in slugs)})"
        )
        or []
    )
    city_by_slug = {c["slug"]: c for c in cities}

    google_key = get_env("GOOGLE_MAPS_API_KEY", dev_vars) if args.use_google else ""
    geocoder = LayeredGeocoder(
        sb=sb,
        google_api_key=google_key,
        google_monthly_cap=int(get_env("GOOGLE_GEO_MONTHLY_LIMIT", dev_vars, "8500")),
        enable_osm=True,
        dry_run=args.dry_run,
    )
    resolver = PublisherArticleResolver(max_feeds=40)
    memory = EventVenueMemory(sb)
    bases_by_city = {s: curated_bases(s) for s in slugs}

    updated = 0
    print(f"Eventos sem local: {len(rows)} | cidades: {len(slugs)} | dry_run={args.dry_run}")
    done: set[str] = set()
    for r in rows + rows:  # 2ª passada: matérias do mesmo evento herdam o local descoberto na 1ª
        if r["id"] in done:
            continue
        city = city_by_slug.get(r["city_slug"])
        if not city:
            continue
        item = {
            "titulo": r["titulo"] or "",
            "resumo": r.get("resumo") or "",
            "texto": "",
            "link": r.get("link_principal") or "",
            "source_url": "",
        }
        venue, excerpt = enrich_event_venue(
            item,
            {"titulo": item["titulo"], "resumo": item["resumo"]},
            city,
            resolver,
            bases_by_city.get(r["city_slug"]),
            memory=memory,
        )
        if not venue:
            continue
        done.add(r["id"])
        geo = geocoder.geocode(
            city=city,
            bairro=r.get("bairro") or "",
            endereco="",
            local_nome=venue,
            titulo=item["titulo"],
            resumo=item["resumo"],
            seed_id=r["id"],
        )
        exact = geo["precisao"] == "rua"
        print(
            f"  {'✓' if exact else '~'} {r['city_slug']} | {venue[:55]:55} | {geo['precisao']}/{geo['geo_fonte']} | {item['titulo'][:60]}"
        )
        if args.dry_run:
            updated += 1
            continue
        patch: dict[str, Any] = {"local_nome": venue[:180]}
        if exact:  # só move o ponto quando o local foi encontrado de verdade
            patch.update({"lat": geo["lat"], "lng": geo["lng"], "precisao": "rua", "geo_fonte": geo["geo_fonte"]})
        if excerpt and not item["resumo"]:
            patch["resumo"] = excerpt[:1000]
        sb.patch(f"/rest/v1/occurrences?id=eq.{urllib.parse.quote(r['id'])}", patch)
        updated += 1

    print(f"Concluído | eventos com local: {updated} de {len(rows)} | feeds de portais lidos: {resolver.feeds_fetched}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
